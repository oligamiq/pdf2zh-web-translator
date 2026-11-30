"""Real MIT chatgpt-plan-auth with isolated mocked OAuth/JWKS/Responses HTTP."""
import asyncio
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import httpx
from cryptography.hazmat.primitives.asymmetric import rsa
from chatgpt_plan_auth import ChatGPTCredentials, AuthorizationRequest

sys.path.insert(0,str(Path(__file__).parents[1]/'python'))
import plan_worker
from plan_security import HostIdentifierStore, PlanSecurityError
from test_plan_security import token

class FakeStore:
    def __init__(self, data=None): self.data=data; self.saves=0
    def load(self): return self.data
    def save(self, value): self.data=value; self.saves+=1
    def clear(self): self.data=None


def credentials(*, sharing=True):
    scopes=['openid','profile','chatgpt.tokens.use.direct'] if sharing else ['openid','profile']
    return ChatGPTCredentials(client_id='oaiapp_test',ext_agent_host_id='urn:uuid:7aa181b8-e6bb-4b38-ae2e-e58d381050df',
            sub='user-test',email='local@example.test',access_token='fake-local-access',refresh_token='fake-local-refresh',
            id_token='fake-local-id',expires_at=datetime.now(timezone.utc)+timedelta(hours=1),scopes=scopes)


class IntegrationTests(unittest.TestCase):
    def test_models_only_from_live_account_catalog_and_missing_scope_denied(self):
        requests=[]
        def handler(r):
            requests.append(r)
            self.assertEqual(r.headers['authorization'],'Bearer fake-local-access')
            return httpx.Response(200,json={'models':[{'slug':'available-1'}]})
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler),trust_env=False) as client:
                self.assertEqual(await plan_worker.process('models',store=FakeStore(credentials().as_entry_data()),client=client),[{'slug':'available-1'}])
                with self.assertRaisesRegex(plan_worker.PlanWorkerError,'sharing_not_enabled'):
                    await plan_worker.process('models',store=FakeStore(credentials(sharing=False).as_entry_data()),client=client)
        asyncio.run(run())
        self.assertEqual(len(requests),1)

    def test_infer_calls_public_responses_once_streaming_not_storing_or_retrying(self):
        requests=[]
        sse='\n'.join('data: '+json.dumps(item,ensure_ascii=False)+'\n' for item in [
            {'type':'response.output_text.delta','delta':'安全な日本語'},
            {'type':'response.completed','response':{'status':'completed'}},
        ])
        def handler(r):
            requests.append(r)
            if r.method=='GET': return httpx.Response(200,json={'models':[{'slug':'available-1'}]})
            self.assertEqual(r.url, httpx.URL(plan_worker.RESPONSES_URL))
            self.assertEqual(r.headers['authorization'],'Bearer fake-local-access')
            body=json.loads(r.content)
            self.assertEqual(body['store'],False)
            self.assertEqual(body['stream'],True)
            self.assertEqual(body['model'],'available-1')
            self.assertNotIn('tools',body)
            return httpx.Response(200,content=sse.encode(),headers={'Content-Type':'text/event-stream'})
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler),trust_env=False) as client:
                result=await plan_worker.process('infer',{'model':'available-1',
                       'input':[{'role':'user','content':'paper __MATH_0__'}],
                       'instructions':'Japanese'},store=FakeStore(credentials().as_entry_data()),client=client)
                self.assertEqual(result['text'],'安全な日本語')
        asyncio.run(run())
        self.assertEqual([r.method for r in requests],['GET','POST'])

    def test_infer_on_quota_denial_never_retries_and_propagates_reason_code(self):
        requests=[]
        def handler(r):
            requests.append(r)
            if r.method=='GET': return httpx.Response(200,json={'models':[{'slug':'available-1'}]})
            return httpx.Response(429,json={'error':{'code':'subscription_sharing_usage_limit_exceeded'}})
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler),trust_env=False) as client:
                with self.assertRaisesRegex(plan_worker.PlanWorkerError,'subscription_sharing_usage_limit_exceeded'):
                    await plan_worker.process('infer',{'model':'available-1','input':[{'role':'user','content':'paper'}]},
                            store=FakeStore(credentials().as_entry_data()),client=client)
        asyncio.run(run())
        self.assertEqual([r.method for r in requests],['GET','POST'])

    def test_refresh_rotation_keeps_original_verified_identity_token(self):
        old=credentials()
        old.expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)
        store=FakeStore(old.as_entry_data())
        requests=[]
        def handler(r):
            requests.append(r)
            if r.method=='POST':
                self.assertEqual(str(r.url),'https://auth.openai.com/api/accounts/oauth/token')
                return httpx.Response(200,json={'access_token':'updated-access','refresh_token':'updated-refresh',
                        'id_token':'unverified-replacement', 'scope':'openid profile chatgpt.tokens.use.direct',
                        'expires_in':3600})
            self.assertEqual(r.headers['authorization'],'Bearer updated-access')
            return httpx.Response(200,json={'models':[{'slug':'available-1'}]})
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler),trust_env=False) as client:
                result=await plan_worker.process('models',store=store,client=client)
                self.assertEqual(result,[{'slug':'available-1'}])
        asyncio.run(run())
        self.assertEqual([r.method for r in requests],['POST','GET'])
        self.assertEqual(store.saves,1)
        self.assertEqual(store.data['access_token'],'updated-access')
        self.assertEqual(store.data['refresh_token'],'updated-refresh')
        self.assertEqual(store.data['id_token'],old.id_token)

    def test_login_verifies_id_token_JWKS_before_storing_credentials(self):
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        other=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        signed,jwks=token(key,nonce='fixed-nonce',aud='oaiapp_test')
        forged,_=token(other,nonce='fixed-nonce',aud='oaiapp_test')
        request=AuthorizationRequest(url='https://auth.openai.com/authorize',state='fixed-state',nonce='fixed-nonce',
                code_verifier='verifier',redirect_uri='http://127.0.0.1:1455/auth/callback',
                ext_agent_host_id='urn:uuid:7aa181b8-e6bb-4b38-ae2e-e58d381050df',
                client_id='dynamic_agent_client',registration=True)
        class Server:
            def handle_request(self): return None
            def server_close(self): return None
        class Browser:
            def __init__(self,*a,**kw): pass
            def wait(self,timeout=None): return 0
        async def check(t,expected_saved):
            store=FakeStore()
            def handler(r):
                if r.method=='POST':
                    return httpx.Response(200,json={'access_token':'mock-token','refresh_token':'mock-refresh',
                              'id_token':t,'expires_in':3600,'scope':'openid profile chatgpt.tokens.use.direct'})
                return httpx.Response(200,json=jwks)
            with tempfile.TemporaryDirectory() as root:
                host=HostIdentifierStore(Path(root)/'private')
                with patch('chatgpt_plan_auth.create_authorization_request',return_value=request),\
                     patch('plan_worker._read_callback',return_value=(Server(),{'path':'/auth/callback?code=abc&state=fixed-state&client_id=oaiapp_test'})),\
                     patch('plan_worker.subprocess.Popen',Browser),\
                     patch.object(host,'ensure_id',return_value=request.ext_agent_host_id):
                    async with httpx.AsyncClient(transport=httpx.MockTransport(handler),trust_env=False) as http:
                        if expected_saved:
                            result=await plan_worker._login(store,http,host)
                            self.assertEqual(result['status'],'connected')
                            self.assertTrue(result['sharing'])
                        else:
                            with self.assertRaises(PlanSecurityError):
                                await plan_worker._login(store,http,host)
            self.assertEqual(store.saves,1 if expected_saved else 0)
        asyncio.run(check(signed,True))
        asyncio.run(check(forged,False))
