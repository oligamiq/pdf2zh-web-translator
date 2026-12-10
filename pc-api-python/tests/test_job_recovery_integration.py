"""Synthetic agent E2E for incomplete router results and per-attempt progress."""
import asyncio
import contextlib
import os
import tempfile
import unittest
from unittest.mock import patch

import httpx
from test_agent_quota_integration import main, router


class JobRecoveryIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def run_synthetic(self, *, recover_on_second_pass):
        claimed = False
        terminal_event = asyncio.Event()
        calls = []
        engines = []
        key = 'synthetic_job_recovery'

        class MockClient:
            def __init__(self, *args, **kwargs): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return None
            async def post(self, url, *, json=None, headers=None, **kwargs):
                nonlocal claimed
                suffix = str(url).split('/agent')[-1]
                calls.append((suffix, json))
                if suffix == '/claim':
                    job = None
                    if not claimed:
                        claimed = True
                        job = {'id': key, 'claimed_at': '2026-12-08T12:00:00.000Z',
                               'provider_snapshots': [
                                   {'id': 'gateway', 'provider_type': 'openai_compatible',
                                    'display_name': 'Gemini Gateway',
                                    'base_url': 'https://pdftr.oligami.workers.dev/internal/gemini/v1',
                                    'model': 'gemini-3.1-flash-lite', 'api_key': 'synthetic'},
                                   {'id': 'free', 'provider_type': 'siliconflow_free',
                                    'display_name': 'SiliconFlow Free Fallback'}]}
                    return httpx.Response(200,json={'job':job},request=httpx.Request('POST',url))
                if suffix.endswith(('/succeeded','/failed','/defer')):
                    terminal_event.set()
                return httpx.Response(200,json={'ok': True},request=httpx.Request('POST',url))

        async def translate(settings, path):
            engines.append(settings.kwargs['translate_engine_settings']['translate_engine_type'])
            state = router.ROUTER_STATES[key]
            state['router_request_outcomes'] = {
                'missing': bool(recover_on_second_pass and len(engines) == 2)
            }
            yield {'type':'progress_update', 'overall_progress':99, 'phase':'processing'}
            yield {'type':'finish', 'overall_progress':100, 'phase':'completed'}

        with tempfile.TemporaryDirectory(prefix='pdftr-cached-recovery-') as tmp:
            with patch.object(main, 'OUTPUT_DIR', tmp), patch.object(main, 'LOG_DIR', tmp), \
                 patch.object(main, 'WAKE_EVENT', asyncio.Event()), \
                 patch.object(main, 'do_translate_async_stream', translate), \
                 patch.object(main.httpx, 'AsyncClient', MockClient), \
                 patch.object(main, 'validate_translation_language', return_value=None, create=True), \
                 patch.dict(os.environ, {
                     'WORKER_API_BASE_URL': 'https://worker.example',
                     'AGENT_TOKEN': 'synthetic-token',
                     'PDFTR_ENABLE_NATIVE_SILICONFLOW_FALLBACK': '0'
                 }):
                task = asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(terminal_event.wait(),timeout=5)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                    router.ROUTER_STATES.pop(key, None)
        return engines, calls

    async def test_first_pass_missing_second_pass_recovers_without_free_fallback(self):
        engines, calls = await self.run_synthetic(recover_on_second_pass=True)
        self.assertEqual(engines,['OpenAICompatible','OpenAICompatible'])
        names=[n for n,_ in calls]
        self.assertIn('/jobs/synthetic_job_recovery/succeeded',names)
        self.assertNotIn('/jobs/synthetic_job_recovery/failed',names)
        updates=[body for n,body in calls if n.endswith('/progress')]
        epochs=[u.get('execution_metadata',{}).get('attempt_epoch') for u in updates
                if u.get('execution_metadata',{}).get('attempt_epoch')]
        self.assertGreater(len(set(epochs)),1,'second pass needs a fresh epoch')
        old_epoch=min(epochs)
        new_epoch=max(epochs)
        self.assertTrue(any(u.get('progress_percent')==99 and
                            u.get('execution_metadata',{}).get('attempt_epoch')==old_epoch for u in updates))
        self.assertTrue(any(u.get('progress_percent')<=20 and
                            u.get('execution_metadata',{}).get('attempt_epoch')==new_epoch for u in updates),
                        'new attempt must report fresh low progress, not inherited 99%')

    async def test_gateway_503_wait_deferred_before_any_free_provider_fallback(self):
        job_id='synthetic_upstream503_defer'
        claimed=False
        done=asyncio.Event()
        released=asyncio.Event()
        posted=[]
        engines=[]

        class MockClient:
            def __init__(self,*a,**kw): pass
            async def __aenter__(self): return self
            async def __aexit__(self,*a): return None
            async def post(self,url,*,json=None,headers=None,**kw):
                nonlocal claimed
                suffix=str(url).split('/agent')[-1]
                posted.append((suffix,json))
                if suffix=='/claim':
                    job=None
                    if not claimed:
                        claimed=True
                        job={'id':job_id,'claimed_at':'2026-12-10T10:00:00.000Z',
                             'provider_snapshots':[
                                 {'id':'gateway','provider_type':'openai_compatible',
                                  'display_name':'Gemini Gateway',
                                  'base_url':'https://pdftr.oligami.workers.dev/internal/gemini/v1',
                                  'model':'gemini-3.1-flash-lite','api_key':'synthetic'},
                                 {'id':'free','provider_type':'siliconflow_free',
                                  'display_name':'SiliconFlow Free'},
                             ]}
                    return httpx.Response(200,json={'job':job},request=httpx.Request('POST',url))
                if suffix.endswith(('/failed','/succeeded','/defer')):
                    done.set()
                if suffix.endswith('/defer'):
                    return httpx.Response(200,json={'ok':True,'status':'queued'},request=httpx.Request('POST',url))
                return httpx.Response(200,json={'ok':True},request=httpx.Request('POST',url))

        async def stream(settings,path):
            engines.append(settings.kwargs['translate_engine_settings']['translate_engine_type'])
            state=router.ROUTER_STATES[job_id]
            try:
                yield {'type':'progress_update','overall_progress':25,'phase':'processing'}
                state['quota_defer_seconds']=900
                state['quota_defer_reason']='provider_unavailable'
                state['quota_defer_event'].set()
                await asyncio.Event().wait()
            finally:
                released.set()

        with tempfile.TemporaryDirectory(prefix='pdftr-503-defer-test-') as tmp:
            with patch.object(main,'OUTPUT_DIR',tmp),patch.object(main,'LOG_DIR',tmp), \
                 patch.object(main,'WAKE_EVENT',asyncio.Event()), \
                 patch.object(main,'do_translate_async_stream',stream), \
                 patch.object(main.httpx,'AsyncClient',MockClient), \
                 patch.dict(os.environ,{'WORKER_API_BASE_URL':'https://worker.example',
                                        'AGENT_TOKEN':'synthetic-token'}):
                task=asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(done.wait(),timeout=5)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError): await task
                    router.ROUTER_STATES.pop(job_id,None)
        self.assertEqual(engines,['OpenAICompatible'])
        self.assertTrue(released.is_set(),'native writer must be closed before durable requeue')
        reports=[(name,body) for name,body in posted if name.endswith('/defer')]
        self.assertEqual(len(reports),1)
        self.assertEqual(reports[0][1]['reason'],'provider_unavailable')
        self.assertEqual(reports[0][1]['retry_after_seconds'],900)
        self.assertFalse(any(name.endswith(('/failed','/succeeded')) for name,_ in posted))
        self.assertTrue(any(name.endswith('/progress') and
            body.get('progress_phase')=='waiting_provider' for name,body in posted))

    async def test_native_only_free_provider_is_stopped_when_progress_stalls(self):
        claimed=False
        finished=asyncio.Event()
        posted=[]
        class MockClient:
            def __init__(self,*a,**kw): pass
            async def __aenter__(self):return self
            async def __aexit__(self,*a):return None
            async def post(self,url,*,json=None,headers=None,**kw):
                nonlocal claimed
                endpoint=str(url).split("/agent")[-1]
                posted.append((endpoint,json))
                if endpoint=="/claim":
                    job=None
                    if not claimed:
                        claimed=True
                        job={"id":"synthetic_native_stall", "claimed_at":"2026-12-08T12:00:00.000Z",
                             "provider_snapshots":[{"id":"free","provider_type":"siliconflow_free",
                             "display_name":"SiliconFlow Free"}]}
                    return httpx.Response(200,json={"job":job},request=httpx.Request("POST",url))
                if endpoint.endswith(("/succeeded","/failed","/defer")):
                    finished.set()
                return httpx.Response(200,json={"ok":True},request=httpx.Request("POST",url))
        async def stalled(settings,path):
            yield {"type":"progress_update","overall_progress":52,"phase":"processing"}
            await asyncio.Event().wait()
        with tempfile.TemporaryDirectory(prefix="pdftr-native-stall-") as tmp:
            with patch.object(main,"OUTPUT_DIR",tmp),patch.object(main,"LOG_DIR",tmp),                 patch.object(main,"WAKE_EVENT",asyncio.Event()),                 patch.object(main,"do_translate_async_stream",stalled),                 patch.object(main.httpx,"AsyncClient",MockClient),                 patch.dict(os.environ,{"WORKER_API_BASE_URL":"https://worker.example",
                     "AGENT_TOKEN":"synthetic-token","PDFTR_NATIVE_IDLE_SECONDS":"1",
                     "PDFTR_NATIVE_MAX_SECONDS":"4"}):
                task=asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(finished.wait(),timeout=5)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError): await task
                    router.ROUTER_STATES.pop("synthetic_native_stall",None)
        self.assertIn("/jobs/synthetic_native_stall/failed",[name for name,_ in posted])
        final=[body for name,body in posted if name.endswith("/failed")][-1]
        self.assertIn("no progress",final["error_message"])
        self.assertNotIn("IPC error",final["error_message"])
        self.assertNotIn("/jobs/synthetic_native_stall/succeeded",[name for name,_ in posted])

    async def test_persistent_missing_result_stops_after_budget_and_never_publishes(self):
        engines, calls=await self.run_synthetic(recover_on_second_pass=False)
        self.assertEqual(engines,['OpenAICompatible','OpenAICompatible'])
        names=[n for n,_ in calls]
        self.assertIn('/jobs/synthetic_job_recovery/failed',names)
        self.assertNotIn('/jobs/synthetic_job_recovery/succeeded',names)


if __name__=='__main__':
    unittest.main()
