"""Plan worker contract tests are all offline and do not consume subscription quota."""
import asyncio
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock
sys.path.insert(0,str(Path(__file__).parents[1]/'python'))
from plan_worker import consume_response_stream, parse_authorization_callback, validate_request_body, PlanWorkerError, _read_callback, _wait_for_callback


class PlanWorkerTests(unittest.TestCase):
    def test_response_requires_completion_and_exact_deltas(self):
        async def chunks():
            yield 'event: response.created'
            yield 'data: '+json.dumps({'type':'response.created'})
            yield ''
            for delta in ['日本語',' __MATH_0__']:
                yield 'data: '+json.dumps({'type':'response.output_text.delta','delta':delta})
                yield ''
            yield 'data: '+json.dumps({'type':'response.completed','response':{'status':'completed'}})
        self.assertEqual(asyncio.run(consume_response_stream(chunks())),'日本語 __MATH_0__')

    def test_incomplete_or_failed_inference_is_never_returned(self):
        async def incomplete():
            yield 'data: '+json.dumps({'type':'response.output_text.delta','delta':'partial'})
        async def failed():
            yield 'data: '+json.dumps({'type':'response.failed','response':{'status':'failed'}})
        for gen in (incomplete,failed):
            with self.assertRaises(PlanWorkerError):
                asyncio.run(consume_response_stream(gen()))

    def test_subscription_request_must_not_support_tools_or_parameters(self):
        payload=validate_request_body({'model':'test-model','input':[{'role':'user','content':'Translate __MATH_0__'}],
                                       'instructions':'Japanese only'})
        self.assertEqual(payload['store'],False)
        self.assertEqual(payload['stream'],True)
        self.assertEqual(payload['model'],'test-model')
        self.assertNotIn('tools',payload)
        for extra in ['tools','temperature','background','previous_response_id','model_override']:
            with self.assertRaises(PlanWorkerError):
                validate_request_body({'model':'test-model','input':[{'role':'user','content':'x'}],extra:[]})

    def test_oauth_callback_ignores_unrelated_requests_and_invalid_state(self):
        import concurrent.futures
        import httpx
        server,result=_read_callback(expected_state='good-state',port=0,timeout=0.4)
        try:
            port=server.server_address[1]
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                pending=executor.submit(_wait_for_callback,server,result,timeout=4)
                with httpx.Client(trust_env=False,timeout=2) as client:
                    origin=f'http://127.0.0.1:{port}'
                    self.assertEqual(client.get(origin+'/favicon.ico').status_code,404)
                    self.assertEqual(client.get(origin+'/auth/callback?code=wrong&state=bad-state').status_code,404)
                    self.assertIsNone(result['path'])
                    # A legitimate OAuth callback must still be accepted after noise.
                    genuine='/auth/callback?code=valid-code&state=good-state&client_id=oaiapp_abc'
                    self.assertEqual(client.get(origin+genuine).status_code,200)
                    self.assertEqual(pending.result(timeout=4),genuine)
                    self.assertEqual(result['path'],genuine)
        finally:
            server.server_close()

    def test_callback_bind_state_and_issued_client_id(self):
        result=parse_authorization_callback('/auth/callback?code=ok&state=original&client_id=oaiapp_abc',
                                            expected_state='original',registration=True,existing_client_id=None)
        self.assertEqual(result['client_id'],'oaiapp_abc')
        for uri in ['/evil?code=ok&state=original&client_id=oaiapp_abc',
                    '/auth/callback?code=ok&state=wrong&client_id=oaiapp_abc',
                    '/auth/callback?code=ok&state=original&client_id=dynamic_agent_client']:
            with self.assertRaises(PlanWorkerError):
                parse_authorization_callback(uri,expected_state='original',registration=True,existing_client_id=None)
        with self.assertRaises(PlanWorkerError):
            parse_authorization_callback('/auth/callback?code=ok&state=original&client_id=oaiapp_new',
                                         expected_state='original',registration=False,existing_client_id='oaiapp_old')
