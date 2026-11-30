"""Strict SIWC identity verification and safe local host identity persistence.

Independent PDFTR code, not copied from OpenAI's noncommercial DevKit.
"""
from __future__ import annotations
import base64
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import time
from uuid import UUID, uuid4


class PlanSecurityError(RuntimeError):
    pass


def _decode_urlsafe(value: str, limit=8192) -> bytes:
    if not isinstance(value, str) or not value or len(value) > limit or not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise PlanSecurityError('Invalid signed identity token encoding.')
    try:
        return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))
    except (ValueError, base64.binascii.Error) as exc:
        raise PlanSecurityError('Invalid identity encoding.') from exc


def verify_openai_id_token_jwks(token: str, jwks: dict, *, client_id: str, nonce: str) -> dict:
    """Verify OpenAI RSA/JWKS signature *before* trusting any identity claims."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    if not isinstance(token, str) or len(token) > 16000:
        raise PlanSecurityError('Invalid identity token length.')
    parts = token.split('.')
    if len(parts) != 3:
        raise PlanSecurityError('Invalid signed identity format.')
    try:
        header = json.loads(_decode_urlsafe(parts[0], 512))
        claims = json.loads(_decode_urlsafe(parts[1], 8192))
        signature = _decode_urlsafe(parts[2], 8192)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PlanSecurityError('Invalid signed identity JSON.') from exc
    if not isinstance(header, dict) or not isinstance(claims, dict) or header.get('alg') != 'RS256':
        raise PlanSecurityError('Unsupported or unsigned identity token.')
    kid = header.get('kid')
    if not isinstance(kid, str) or not kid or len(kid) > 256 or not isinstance(jwks, dict):
        raise PlanSecurityError('Missing verified identity key.')
    keys = jwks.get('keys')
    if not isinstance(keys, list) or len(keys) > 100:
        raise PlanSecurityError('Invalid OpenAI key set.')
    matches = [key for key in keys if isinstance(key, dict) and key.get('kid') == kid and
               key.get('kty') == 'RSA' and key.get('alg', 'RS256') == 'RS256' and
               key.get('use', 'sig') == 'sig']
    if len(matches) != 1:
        raise PlanSecurityError('Ambiguous or unknown identity signing key.')
    key = matches[0]
    try:
        n = int.from_bytes(_decode_urlsafe(key['n'], 2048), 'big')
        e = int.from_bytes(_decode_urlsafe(key['e'], 64), 'big')
        if n.bit_length() < 2048 or not (3 <= e <= 65537):
            raise PlanSecurityError('Untrusted identity key parameters.')
        rsa.RSAPublicNumbers(e, n).public_key().verify(
            signature, f'{parts[0]}.{parts[1]}'.encode('ascii'),
            padding.PKCS1v15(), hashes.SHA256(),
        )
    except (ValueError, TypeError, KeyError, InvalidSignature) as exc:
        raise PlanSecurityError('ID token signature verification failed.') from exc
    now = time.time()
    aud = claims.get('aud')
    audiences = [aud] if isinstance(aud, str) else aud
    if not isinstance(audiences, list) or client_id not in audiences:
        raise PlanSecurityError('ID token audience mismatch.')
    if claims.get('iss') != 'https://auth.openai.com' or claims.get('nonce') != nonce:
        raise PlanSecurityError('ID token issuer or nonce mismatch.')
    if not isinstance(claims.get('sub'), str) or not claims['sub']:
        raise PlanSecurityError('Missing verified account identity.')
    if type(claims.get('exp')) is not int or claims['exp'] <= now:
        raise PlanSecurityError('Expired identity token.')
    if type(claims.get('nbf', 0)) is not int or claims.get('nbf', 0) > now + 30:
        raise PlanSecurityError('Identity token is not yet valid.')
    if 'iat' in claims and (type(claims['iat']) is not int or claims['iat'] > now + 30):
        raise PlanSecurityError('Invalid identity issued-at time.')
    return claims


class HostIdentifierStore:
    """Persist an opaque, nonsecret, per-installation host ID in owner-only storage."""
    def __init__(self, directory: Path):
        self.directory = Path(directory).expanduser()

    @contextmanager
    def lock(self):
        """Serialize OAuth credential rotation across CLI/Node Python processes."""
        self.ensure_id()
        flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
        path = self.directory / 'credential.lock'
        try:
            fd = os.open(path, flags, 0o600)
        except OSError as exc:
            raise PlanSecurityError('Cannot open private credentials process lock.') from exc
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise PlanSecurityError('Credential process lock must be owner-only.')
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def ensure_id(self) -> str:
        path = self.directory
        if path.is_symlink():
            raise PlanSecurityError('Symlinked credential directory denied.')
        try:
            path.mkdir(mode=0o700, parents=False, exist_ok=True)
        except OSError as exc:
            raise PlanSecurityError('Cannot create private Companion state directory.') from exc
        info = path.stat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PlanSecurityError('Companion state directory must be owner-only.')
        fpath = path / 'host-id'
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
        try:
            fd = os.open(fpath, flags)
        except FileNotFoundError:
            value = f'urn:uuid:{uuid4()}'
            try:
                fd = os.open(fpath, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                             getattr(os, 'O_NOFOLLOW', 0), 0o600)
                with os.fdopen(fd, 'w', encoding='ascii') as f:
                    f.write(value + '\n')
                    f.flush()
                    os.fsync(f.fileno())
            except FileExistsError:
                pass
            except OSError as exc:
                raise PlanSecurityError('Cannot persist stable host ID.') from exc
            try:
                fd = os.open(fpath, flags)
            except OSError as exc:
                raise PlanSecurityError('Could not reopen private host ID.') from exc
        except OSError as exc:
            raise PlanSecurityError('Cannot open private host ID.') from exc
        with os.fdopen(fd, 'r', encoding='ascii') as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise PlanSecurityError('Host ID file must be owner-only regular file.')
            value = f.read(200).strip()
        if not value.startswith('urn:uuid:'):
            raise PlanSecurityError('Invalid persistent host ID.')
        try:
            if UUID(value.removeprefix('urn:uuid:')).version != 4:
                raise ValueError('Not a v4 UUID')
        except ValueError as exc:
            raise PlanSecurityError('Malformed persistent host ID.') from exc
        return value
