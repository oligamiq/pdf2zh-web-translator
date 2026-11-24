import asyncio
import contextlib
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# The production pdf2zh-next package is intentionally not installed on this
# development host. Exercise the real agent control flow with a synthetic,
# deterministic translation generator and real FastAPI/HTTPX types.
if "pdf2zh_next.high_level" not in sys.modules:
    sys.modules["pdf2zh_next"] = types.ModuleType("pdf2zh_next")
    high_level = types.ModuleType("pdf2zh_next.high_level")
    high_level.SettingsModel = lambda **kwargs: types.SimpleNamespace(kwargs=kwargs)
    async def unused_generator(*a, **kw):
        if False:
            yield None
    high_level.do_translate_async_stream = unused_generator
    sys.modules["pdf2zh_next.high_level"] = high_level

import main
import router


class AgentQuotaFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_defers_quota_job_without_trying_other_translation_engine(self):
        terminal_event = asyncio.Event()
        records = []
        claimed = False
        engine_calls = []

        class MockClient:
            def __init__(self, *a, **kw):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return None
            async def post(self, url, *, json=None, headers=None, **kw):
                nonlocal claimed
                suffix = str(url).split("/agent")[-1]
                records.append((suffix, json))
                if suffix == "/claim":
                    if claimed:
                        return httpx.Response(200, json={"job": None}, request=httpx.Request("POST", url))
                    claimed = True
                    job = {"id": "synthetic_quota_job", "claimed_at": "2026-11-24T07:00:00.000Z", "provider_snapshots": [
                        {"id": "primary", "display_name": "Gemini Gateway", "provider_type": "openai_compatible",
                         "base_url": "https://pdftr.oligami.workers.dev/internal/gemini/v1", "model": "gemini-3.1-flash-lite", "api_key": "synthetic"},
                        {"id": "backup", "display_name": "SiliconFlow Free", "provider_type": "siliconflow_free"},
                    ]}
                    return httpx.Response(200, json={"job": job}, request=httpx.Request("POST", url))
                if suffix.endswith("/failed") or suffix.endswith("/succeeded") or suffix.endswith("/defer"):
                    terminal_event.set()
                    if suffix.endswith("/defer"):
                        return httpx.Response(200, json={"ok": True, "status": "queued"},
                                              request=httpx.Request("POST", url))
                return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

        async def translation_stream(settings, input_path):
            engine = settings.kwargs["translate_engine_settings"]["translate_engine_type"]
            engine_calls.append(engine)
            if engine == "OpenAICompatible":
                from hashlib import sha256
                expected="route-"+sha256("synthetic_quota_job".encode()).hexdigest()[:14]
                self.assertEqual(settings.kwargs["translate_engine_settings"]["openai_compatible_model"],expected)
                router.ROUTER_STATES["synthetic_quota_job"]["quota_defer_seconds"] = 900
                yield {"type": "progress_update", "overall_progress": 37, "phase": "processing"}
                raise RuntimeError("simulated Gemini quota 429")
            raise AssertionError("alternative provider must not execute for quota exhaustion")

        with tempfile.TemporaryDirectory(prefix="pdftr-quota-agent-") as tmp:
            with patch.object(main, "OUTPUT_DIR", tmp), patch.object(main, "LOG_DIR", tmp),                  patch.object(main, "do_translate_async_stream", translation_stream),                  patch.object(main.httpx, "AsyncClient", MockClient),                  patch.dict(os.environ, {"WORKER_API_BASE_URL": "https://worker.example",
                                         "AGENT_TOKEN": "test-agent-token"}, clear=False):
                task = asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(terminal_event.wait(), timeout=4)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                    router.ROUTER_STATES.pop("synthetic_quota_job", None)

        deferred = [(suffix, body) for suffix, body in records if suffix.endswith("/defer")]
        failed = [suffix for suffix, _ in records if suffix.endswith("/failed")]
        self.assertEqual(engine_calls, ["OpenAICompatible"])
        self.assertEqual(failed, [])
        self.assertEqual(len(deferred), 1)
        self.assertEqual(deferred[0][1], {"reason": "quota_exhausted", "retry_after_seconds": 900,
             "worker_id": "pc-agent-python-1", "claimed_at": "2026-11-24T07:00:00.000Z"})


    async def test_partial_gemini_errors_fail_job_even_when_engine_emits_finish(self):
        terminal_event=asyncio.Event()
        requests=[]
        claimed=False
        engine_calls=[]
        class MockClient:
            def __init__(self,*a,**kw): pass
            async def __aenter__(self): return self
            async def __aexit__(self,*a): return None
            async def post(self,url,*,json=None,headers=None,**kw):
                nonlocal claimed
                suffix=str(url).split("/agent")[-1]
                requests.append((suffix,json))
                if suffix=="/claim":
                    if claimed:
                        job=None
                    else:
                        claimed=True
                        job={
                            "id":"synthetic_partial_job",
                            "claimed_at":"2026-11-24T07:00:00.000Z",
                            "provider_snapshots":[{
                                "id":"g1","display_name":"Gemini Gateway",
                                "provider_type":"openai_compatible",
                                "base_url":"https://pdftr.oligami.workers.dev/internal/gemini/v1",
                                "model":"gemini-3.1-flash-lite","api_key":"synthetic",
                            }],
                        }
                    return httpx.Response(200,json={"job":job},request=httpx.Request("POST",url))
                if suffix.endswith(("/succeeded","/failed","/defer")):
                    terminal_event.set()
                return httpx.Response(200,json={"ok":True},request=httpx.Request("POST",url))
        async def translation_stream(settings,input_path):
            engine_calls.append(settings.kwargs["translate_engine_settings"]["translate_engine_type"])
            state=router.ROUTER_STATES["synthetic_partial_job"]
            state["stats"]["g1"]={
                "provider_snapshot_id":"g1","total_requests":25,
                "success_count":23,"failure_count":2,"rate_limit_count":0,
                "last_http_status":200,"last_error":None,
            }
            state["consecutive_router_failures"]=0  # later successful segments masked earlier errors
            yield {"type":"progress_update","overall_progress":80,"phase":"processing"}
            yield {"type":"finish","overall_progress":100,"phase":"completed"}
        with tempfile.TemporaryDirectory(prefix="pdftr-partial-gemini-agent-") as tmp:
            with patch.object(main,"OUTPUT_DIR",tmp),patch.object(main,"LOG_DIR",tmp),                 patch.object(main,"WAKE_EVENT",asyncio.Event()),                 patch.object(main,"do_translate_async_stream",translation_stream),                 patch.object(main.httpx,"AsyncClient",MockClient),                 patch.dict(os.environ,{"WORKER_API_BASE_URL":"https://worker.example","AGENT_TOKEN":"synthetic-token"}):
                task=asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(terminal_event.wait(),timeout=4)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError): await task
                    router.ROUTER_STATES.pop("synthetic_partial_job",None)
        self.assertEqual(engine_calls,["OpenAICompatible"])
        self.assertIn("/jobs/synthetic_partial_job/failed",[name for name,_ in requests])
        self.assertNotIn("/jobs/synthetic_partial_job/succeeded",[name for name,_ in requests])
        self.assertNotIn("/jobs/synthetic_partial_job/defer",[name for name,_ in requests])
        progress=[body for name,body in requests if name=="/jobs/synthetic_partial_job/progress"]
        self.assertTrue(progress)
        self.assertFalse(any(body.get("progress_phase")=="completed" or
                             body.get("progress_percent")==100 for body in progress),
                         "Partial translation must not report 100% / completed before failing")


    async def test_generator_exiting_without_finish_cannot_succeed(self):
        terminal_event=asyncio.Event()
        calls=[]
        already_claimed=False

        class MockClient:
            def __init__(self,*a,**kw): pass
            async def __aenter__(self): return self
            async def __aexit__(self,*a): return None
            async def post(self,url,*,json=None,headers=None,**kw):
                nonlocal already_claimed
                suffix=str(url).split("/agent")[-1]
                calls.append(suffix)
                if suffix=="/claim":
                    job=None
                    if not already_claimed:
                        already_claimed=True
                        job={"id":"synthetic_unfinished_job","claimed_at":"2026-11-24T07:00:00.000Z",
                             "provider_snapshots":[{"id":"g1","display_name":"Gemini Gateway",
                             "provider_type":"openai_compatible",
                             "base_url":"https://pdftr.oligami.workers.dev/internal/gemini/v1",
                             "model":"gemini-3.1-flash-lite","api_key":"synthetic"}]}
                    return httpx.Response(200,json={"job":job},request=httpx.Request("POST",url))
                if suffix.endswith(("/succeeded","/failed","/defer")):
                    terminal_event.set()
                return httpx.Response(200,json={"ok":True},request=httpx.Request("POST",url))

        async def unfinished_generator(settings,input_path):
            yield {"type":"progress_update","overall_progress":72,"phase":"processing"}
            # Generator exits cleanly but an output PDF was never finalized.

        with tempfile.TemporaryDirectory(prefix="pdftr-unfinished-") as tmp:
            with patch.object(main,"OUTPUT_DIR",tmp),patch.object(main,"LOG_DIR",tmp),                 patch.object(main,"WAKE_EVENT",asyncio.Event()),                 patch.object(main,"do_translate_async_stream",unfinished_generator),                 patch.object(main.httpx,"AsyncClient",MockClient),                 patch.dict(os.environ,{"WORKER_API_BASE_URL":"https://worker.example","AGENT_TOKEN":"synthetic-token"}):
                task=asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(terminal_event.wait(),timeout=4)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError): await task
                    router.ROUTER_STATES.pop("synthetic_unfinished_job",None)
        self.assertIn("/jobs/synthetic_unfinished_job/failed",calls)
        self.assertNotIn("/jobs/synthetic_unfinished_job/succeeded",calls)



if __name__ == "__main__":
    unittest.main()
