"""Opt-in encrypted, job-scoped archive for the pdf2zh-next paragraph cache.

This is a staged building block, NOT yet wired into the agent lifecycle.
Plaintext translation snippets must never be copied to the mounted /data volume.
"""
from __future__ import annotations

import hashlib
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import struct
import tempfile
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from quota_defer import router_cache_model

MAGIC = b"PDFTRC01"
HEADER_SIZE = len(MAGIC) + 8 + 12
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ROWS = 100_000
MAX_RETENTION_SECONDS = 7 * 24 * 3600
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
ARCHIVE_NAME_RE = re.compile(r"^[a-f0-9]{64}\.cache$")
TABLE = "_translationcache"


def _job_id(job_id: str) -> str:
    if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
        raise ValueError("Invalid PDFTR job identifier")
    return job_id


def _key(key_hex: str) -> bytes:
    if not isinstance(key_hex, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", key_hex):
        raise ValueError("PDFTR cache encryption key must be 32 bytes as hex")
    return bytes.fromhex(key_hex)


def _folder(store_dir: Path, *, create: bool) -> Path:
    path = Path(store_dir)
    if path.is_symlink():
        raise ValueError("PDFTR cache archive directory is a symlink")
    if create:
        path.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not path.exists():
        return path
    if not path.is_dir() or path.stat().st_mode & 0o077:
        raise ValueError("PDFTR cache archive directory must be private")
    return path


def job_archive_path(job_id: str, store_dir: Path) -> Path:
    digest = hashlib.sha256(_job_id(job_id).encode("utf-8")).hexdigest()
    return Path(store_dir) / f"{digest}.cache"


def _aad(job_id: str, expiry: int) -> bytes:
    return f"pdftr:cache-v1:{job_id}:{expiry}".encode("utf-8")



def archive_expiry_for_claim(job: dict, now: int) -> int | None:
    """Never invent an expiry when D1 has not sent trusted retention metadata."""
    if not isinstance(job, dict):
        return None
    owner = job.get("owner_type")
    if owner not in ("public", "firebase"):
        return None
    value = job.get("public_expires_at") if owner == "public" else job.get("created_at")
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        stamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        origin = int(stamp.timestamp())
    except (ValueError, OverflowError):
        return None
    if owner == "public":
        deadline = min(origin, now + 24 * 3600)
    else:
        deadline = min(origin + MAX_RETENTION_SECONDS, now + MAX_RETENTION_SECONDS)
    return deadline if deadline > now else None


def _matches_job(translate_engine, params, model):
    if translate_engine != "openai" or not isinstance(params, str) or len(params) > 500_000:
        return False
    try:
        parsed = json.loads(params)
        return isinstance(parsed, dict) and parsed.get("model") == model
    except (json.JSONDecodeError, TypeError, ValueError):
        return False


def _connect(db_path: Path):
    path = Path(db_path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Translation cache SQLite database missing or symlink")
    db = sqlite3.connect(path, timeout=10.0)
    db.execute("PRAGMA busy_timeout=10000")
    return db


def archive_job_cache(
    job_id: str, expires_at: int, key_hex: str,
    db_path: Path, store_dir: Path, *, now: int | None = None,
) -> int:
    """Encrypt only this job's cached paragraphs; do not remove live rows yet."""
    job_id = _job_id(job_id)
    key = _key(key_hex)
    now = int(time.time()) if now is None else int(now)
    if type(expires_at) is not int or expires_at <= now or expires_at > now + MAX_RETENTION_SECONDS:
        raise ValueError("Archive expiration must be future and within retention bound")
    folder = _folder(store_dir, create=True)
    target = job_archive_path(job_id, folder)
    if target.is_symlink():
        raise ValueError("Archive destination symlink is forbidden")
    model = router_cache_model(job_id)
    rows = []
    with closing(_connect(db_path)) as db, db:
        for engine, params, original, translation in db.execute(
            f"SELECT translate_engine, translate_engine_params, original_text, translation FROM {TABLE}"
        ):
            if _matches_job(engine, params, model):
                if type(original) is not str or type(translation) is not str:
                    raise ValueError("Translation archive contains invalid text")
                rows.append([engine, params, original, translation])
                if len(rows) > MAX_ROWS:
                    raise ValueError("Translation archive exceeds max row count")
    if not rows:
        return 0
    payload = json.dumps({"version":1, "rows":rows}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_ARCHIVE_BYTES - 256:
        raise ValueError("Translation archive exceeds size limit")
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, payload, _aad(job_id, expires_at))
    blob = MAGIC + struct.pack(">Q", expires_at) + nonce + ciphertext
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".pdftr-cache-", dir=folder, delete=False) as tmp:
            tmp_path = Path(tmp.name)
            os.fchmod(tmp.fileno(), 0o600)
            tmp.write(blob)
            tmp.flush()
            os.fsync(tmp.fileno())
        if target.is_symlink():
            raise ValueError("Archive destination changed to symlink")
        os.replace(tmp_path, target)
        tmp_path = None
        # Persist directory entry, not merely the ciphertext file contents.
        dir_fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
    return len(rows)


def restore_job_cache(
    job_id: str, now: int, key_hex: str,
    db_path: Path, store_dir: Path,
) -> int:
    """Validate and restore an authenticated same-job cache archive atomically."""
    job_id = _job_id(job_id)
    key = _key(key_hex)
    folder = _folder(store_dir, create=False)
    path = job_archive_path(job_id, folder)
    if not path.exists():
        return 0
    if path.is_symlink() or not path.is_file():
        raise ValueError("Cache archive must be an ordinary file")
    if path.stat().st_size > MAX_ARCHIVE_BYTES or path.stat().st_size < HEADER_SIZE + 16:
        raise ValueError("Invalid cache archive size")
    data = path.read_bytes()
    if data[:len(MAGIC)] != MAGIC:
        raise ValueError("Invalid cache archive format")
    expires_at = struct.unpack(">Q", data[len(MAGIC):len(MAGIC)+8])[0]
    if expires_at <= int(now):
        path.unlink(missing_ok=True)
        return 0
    if expires_at > int(now) + MAX_RETENTION_SECONDS:
        raise ValueError("Cache archive expiration exceeds permitted retention")
    nonce = data[len(MAGIC)+8:HEADER_SIZE]
    try:
        plain = AESGCM(key).decrypt(nonce, data[HEADER_SIZE:], _aad(job_id, expires_at))
    except (InvalidTag, ValueError) as e:
        raise ValueError("Invalid cache archive authentication") from e
    if len(plain) > MAX_ARCHIVE_BYTES - 256:
        raise ValueError("Cache archive plaintext is too large")
    try:
        parsed = json.loads(plain)
    except (ValueError, UnicodeError) as e:
        raise ValueError("Invalid cache archive payload") from e
    if not isinstance(parsed, dict) or parsed.get("version") != 1 or not isinstance(parsed.get("rows"), list):
        raise ValueError("Invalid cache archive schema")
    rows = parsed["rows"]
    if len(rows) > MAX_ROWS:
        raise ValueError("Cache archive contains too many rows")
    model = router_cache_model(job_id)
    for row in rows:
        if (not isinstance(row, list) or len(row) != 4
            or not _matches_job(row[0], row[1], model)
            or type(row[2]) is not str or type(row[3]) is not str):
            raise ValueError("Cache archive contains invalid or foreign-job rows")
    # All validation is finished before the first SQLite write.
    with closing(_connect(db_path)) as db, db:
        db.executemany(
            f"""INSERT OR REPLACE INTO {TABLE}
                (translate_engine, translate_engine_params, original_text, translation)
                VALUES(?,?,?,?)""", rows
        )
    return len(rows)


def purge_job_cache(
    job_id: str, db_path: Path, store_dir: Path, *, delete_archive: bool = True,
) -> int:
    """Scrub the job's in-process SQLite rows; optionally delete its archive."""
    job_id = _job_id(job_id)
    folder = _folder(store_dir, create=False)
    target = job_archive_path(job_id, folder)
    if delete_archive and target.is_symlink():
        target.unlink()
    elif delete_archive:
        target.unlink(missing_ok=True)
    model = router_cache_model(job_id)
    ids = []
    # The container might have been replaced, dropping its ephemeral SQLite DB
    # while the encrypted archive is still on the durable volume.
    if not Path(db_path).exists():
        return 0
    with closing(_connect(db_path)) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        for row_id, engine, params in db.execute(
            f"SELECT id, translate_engine, translate_engine_params FROM {TABLE}"
        ):
            if _matches_job(engine, params, model):
                ids.append((row_id,))
        if ids:
            db.executemany(f"DELETE FROM {TABLE} WHERE id=?", ids)
    # The real engine uses WAL; truncate the WAL containing historical plaintext.
    if ids:
        with closing(_connect(db_path)) as db, db:
            checkpoint = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if checkpoint and checkpoint[0] != 0:
                raise RuntimeError("Translation cache WAL could not be truncated")
    return len(ids)


def sweep_expired_archives(store_dir: Path, now: int) -> int:
    """Delete expired archives by their *opaque* headers without decrypting."""
    folder = _folder(store_dir, create=False)
    if not folder.exists():
        return 0
    removed = 0
    for path in folder.iterdir():
        # An interrupted atomic write can leave a fully encrypted temporary
        # file. Never retain those abandoned copies beyond a short grace period.
        if path.name.startswith(".pdftr-cache-"):
            if path.lstat().st_mtime <= int(now) - 3600:
                path.unlink(missing_ok=True)
                removed += 1
            continue
        if not ARCHIVE_NAME_RE.fullmatch(path.name):
            continue
        if path.is_symlink() or not path.is_file():
            path.unlink(missing_ok=True)
            removed += 1
            continue
        try:
            with path.open("rb") as stream:
                header = stream.read(HEADER_SIZE)
            if len(header) < HEADER_SIZE or not header.startswith(MAGIC):
                overdue = True
            else:
                expires = struct.unpack(">Q", header[len(MAGIC):len(MAGIC)+8])[0]
                overdue = expires <= int(now)
        except OSError:
            overdue = False
        if overdue:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


ROUTER_JOB_MODEL_RE = re.compile(r"^route-[a-f0-9]{14}$")


def scrub_stale_router_cache(db_path: Path) -> int:
    """On PC process startup, erase plaintext from interrupted job attempts.

    The durable per-job encrypted archive (when configured) is intentionally
    unaffected. The agent reloads only the exact claimed job from that archive.
    Other providers and older non-scoped cache entries are not modified.
    """
    if not Path(db_path).exists():
        return 0
    ids = []
    with closing(_connect(db_path)) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        for row_id, engine, params in db.execute(
            f"SELECT id, translate_engine, translate_engine_params FROM {TABLE}"
        ):
            if engine != "openai":
                continue
            try:
                config = json.loads(params)
            except (TypeError, ValueError):
                continue
            if isinstance(config, dict) and ROUTER_JOB_MODEL_RE.fullmatch(str(config.get("model", ""))):
                ids.append((row_id,))
        if ids:
            db.executemany(f"DELETE FROM {TABLE} WHERE id=?", ids)
    if ids:
        with closing(_connect(db_path)) as db, db:
            checkpoint = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if checkpoint and checkpoint[0] != 0:
                raise RuntimeError("Stale translation cache WAL could not be truncated")
    return len(ids)
