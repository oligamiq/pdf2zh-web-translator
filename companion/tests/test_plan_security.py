"""Security tests for independent MIT SIWC OAuth integration; no network or account."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone, timedelta
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives import hashes

sys.path.insert(0, str(Path(__file__).parents[1] / 'python'))
from plan_security import verify_openai_id_token_jwks, HostIdentifierStore, PlanSecurityError
from plan_store import KeyringCredentials, PlanStoreError
from plan_worker import validate_credential_host


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def token(priv, *, nonce='expected', aud='oaiapp_test', subject='user-test'):
    pub = priv.public_key().public_numbers()
    jwks = {'keys':[{'kty':'RSA','alg':'RS256','use':'sig','kid':'key-1',
                     'n':b64(pub.n.to_bytes((pub.n.bit_length()+7)//8,'big')),
                     'e':b64(pub.e.to_bytes((pub.e.bit_length()+7)//8,'big'))}]}
    head=b64(json.dumps({'alg':'RS256','typ':'JWT','kid':'key-1'}).encode())
    body=b64(json.dumps({'iss':'https://auth.openai.com','aud':aud,'sub':subject,
              'nonce':nonce,'iat':int(datetime.now(timezone.utc).timestamp())-5,
              'exp':int((datetime.now(timezone.utc)+timedelta(hours=1)).timestamp())}).encode())
    raw=f'{head}.{body}'.encode()
    signature=b64(priv.sign(raw,padding.PKCS1v15(),hashes.SHA256()))
    return f'{head}.{body}.{signature}', jwks


class SecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private_key=rsa.generate_private_key(public_exponent=65537,key_size=2048)

    def test_correct_signed_token_and_required_claims(self):
        jwt,jwks=token(self.private_key)
        claims=verify_openai_id_token_jwks(jwt,jwks,client_id='oaiapp_test',nonce='expected')
        self.assertEqual(claims['sub'],'user-test')

    def test_forged_signature_rejected_before_any_identity_is_trusted(self):
        jwt,jwks=token(self.private_key)
        other=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        forged,_=token(other)
        tampered=jwt.rsplit('.',1)[0]+'.'+forged.rsplit('.',1)[1]
        with self.assertRaises(PlanSecurityError):
            verify_openai_id_token_jwks(tampered,jwks,client_id='oaiapp_test',nonce='expected')

    def test_wrong_issuer_audience_nonce_or_missing_subject_rejected(self):
        jwt,jwks=token(self.private_key)
        for cid,nonce in [('wrong','expected'),('oaiapp_test','wrong')]:
            with self.assertRaises(PlanSecurityError):
                verify_openai_id_token_jwks(jwt,jwks,client_id=cid,nonce=nonce)
        no_sub,_=token(self.private_key,subject='')
        with self.assertRaises(PlanSecurityError):
            verify_openai_id_token_jwks(no_sub,jwks,client_id='oaiapp_test',nonce='expected')

    def test_disallow_malformed_and_unsigned_tokens(self):
        for jwt in ['abc','a.b.c','e30.e30.', '']:
            with self.assertRaises(PlanSecurityError):
                verify_openai_id_token_jwks(jwt,{'keys':[]},client_id='a',nonce='b')

    def test_host_id_is_stable_private_and_does_not_contain_account_data(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'private'
            a=HostIdentifierStore(path)
            one=a.ensure_id()
            self.assertTrue(one.startswith('urn:uuid:'))
            self.assertEqual(one,HostIdentifierStore(path).ensure_id())
            self.assertEqual((path.stat().st_mode & 0o777),0o700)
            self.assertEqual(((path/'host-id').stat().st_mode & 0o777),0o600)
            self.assertEqual(sorted(p.name for p in path.iterdir()),['host-id'])

    def test_private_host_lock_is_exclusive_and_owner_only(self):
        import fcntl
        import os
        with tempfile.TemporaryDirectory() as root:
            store=HostIdentifierStore(Path(root)/'private')
            with store.lock():
                lock_path=Path(root)/'private'/'credential.lock'
                self.assertEqual(lock_path.stat().st_mode & 0o777,0o600)
                with open(lock_path,'rb') as f:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)

    def test_symlinked_host_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'private'
            path.mkdir(mode=0o700)
            (Path(root)/'elsewhere').write_text('urn:uuid:xxxxxxxx',encoding='utf8')
            (path/'host-id').symlink_to(Path(root)/'elsewhere')
            with self.assertRaises(PlanSecurityError):
                HostIdentifierStore(path).ensure_id()

    def test_stored_registration_cannot_be_used_with_another_host_id(self):
        current='urn:uuid:7aa181b8-e6bb-4b38-ae2e-e58d381050df'
        record={'ext_agent_host_id':current, 'access_token':'private'}
        validate_credential_host(record,current)
        validate_credential_host(None,current)
        with self.assertRaises(PlanSecurityError):
            validate_credential_host(record,'urn:uuid:fbfed1ad-2187-499c-87c3-1cb691c1d3f9')
        with self.assertRaises(PlanSecurityError):
            validate_credential_host({'ext_agent_host_id':''},current)

    def test_keyring_only_storage_requires_secret_tool_and_no_plaintext_fallback(self):
        with tempfile.TemporaryDirectory() as root:
            store=KeyringCredentials(command='/missing/secret-tool')
            with self.assertRaises(PlanStoreError):
                store.load()
            with self.assertRaises(PlanStoreError):
                store.save({'access_token':'private-123','refresh_token':'private-456'})
            self.assertEqual(list(Path(root).iterdir()),[])

    def test_secret_tool_can_be_selected_from_user_scoped_environment(self):
        from unittest.mock import patch
        with patch.dict('os.environ',{'PDFTR_SECRET_TOOL':'/opt/user-local/bin/secret-tool'}):
            self.assertEqual(KeyringCredentials().command,'/opt/user-local/bin/secret-tool')

    def test_keyring_lookup_error_does_not_masquerade_as_missing_credentials(self):
        class Result:
            returncode=1
            stdout=''
            stderr='Unable to connect to Secret Service'
        def unavailable(*args,**kwargs): return Result()
        store=KeyringCredentials(command='secret-tool',run=unavailable)
        with self.assertRaises(PlanStoreError):
            store.load()
        with self.assertRaises(PlanStoreError):
            store.check()

    def test_keyring_storage_roundtrip_through_mocked_secret_tool(self):
        memory=[]
        class Result:
            def __init__(self,stdout='',returncode=0): self.stdout=stdout; self.returncode=returncode
        def runner(argv,**kwargs):
            if argv[1]=='lookup': return Result(memory[0] if memory else '')
            if argv[1]=='store': memory[:]=[kwargs['input']]; return Result()
            if argv[1]=='clear': memory.clear(); return Result()
            raise AssertionError(argv)
        store=KeyringCredentials(command='secret-tool',run=runner)
        data={'access_token':'secret','refresh_token':'rotating'}
        store.save(data)
        self.assertEqual(store.load(),data)
        store.clear()
        self.assertIsNone(store.load())
