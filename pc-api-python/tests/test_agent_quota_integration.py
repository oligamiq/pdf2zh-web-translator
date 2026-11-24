import asyncio
import contextlib
import os
import json
import sqlite3
import datetime as dt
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
                    job = {"id": "synthetic_quota_job", "claimed_at": "2026-11-24T07:00:00.000Z",
                           "owner_type": "public",
                           "public_expires_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=2)).isoformat(),
                           "created_at": dt.datetime.now(dt.timezone.utc).isoformat(), "provider_snapshots": [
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
                with sqlite3.connect(cache_db) as database:
                    database.execute("INSERT INTO _translationcache (translate_engine, translate_engine_params, original_text, translation) VALUES (?,?,?,?)", (
                        "openai", json.dumps({"model": __import__("quota_defer").router_cache_model("synthetic_quota_job")}),
                        "PRIVATE SYNTHETIC CACHE VALUE", "日本語キャッシュ"
                    ))
                yield {"type": "progress_update", "overall_progress": 37, "phase": "processing"}
                raise RuntimeError("simulated Gemini quota 429")
            raise AssertionError("alternative provider must not execute for quota exhaustion")

        with tempfile.TemporaryDirectory(prefix="pdftr-quota-agent-") as tmp:
            cache_db=Path(tmp)/"runtime-cache.sqlite"
            archive_dir=Path(tmp)/"archive"
            with sqlite3.connect(cache_db) as database:
                database.execute("""CREATE TABLE _translationcache (
                    id INTEGER PRIMARY KEY,
                    translate_engine TEXT, translate_engine_params TEXT,
                    original_text TEXT, translation TEXT,
                    UNIQUE(translate_engine,translate_engine_params,original_text))""")
            with patch.object(main, "OUTPUT_DIR", tmp), patch.object(main, "LOG_DIR", tmp),                  patch.object(main, "ENGINE_CACHE_DB", cache_db, create=True),                  patch.object(main, "JOB_CACHE_ARCHIVE_DIR", archive_dir, create=True),                  patch.object(main, "do_translate_async_stream", translation_stream),                  patch.object(main.httpx, "AsyncClient", MockClient),                  patch.dict(os.environ, {"WORKER_API_BASE_URL": "https://worker.example",
                                        "AGENT_TOKEN": "test-agent-token",
                                        "PDFTR_TRANSLATION_CACHE_KEY_HEX": "6a" * 32}, clear=False):
                task = asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(terminal_event.wait(), timeout=4)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                    router.ROUTER_STATES.pop("synthetic_quota_job", None)
            from job_cache_archive import job_archive_path
            durable=job_archive_path("synthetic_quota_job",archive_dir)
            encrypted_blob=durable.read_bytes() if durable.is_file() else b""
            with sqlite3.connect(cache_db) as database:
                live_cache_rows=database.execute("SELECT COUNT(*) FROM _translationcache").fetchone()[0]

        deferred = [(suffix, body) for suffix, body in records if suffix.endswith("/defer")]
        failed = [suffix for suffix, _ in records if suffix.endswith("/failed")]
        self.assertEqual(engine_calls, ["OpenAICompatible"])
        self.assertEqual(failed, [])
        self.assertEqual(len(deferred), 1)
        self.assertEqual(deferred[0][1], {"reason": "quota_exhausted", "retry_after_seconds": 900,
             "worker_id": "pc-agent-python-1", "claimed_at": "2026-11-24T07:00:00.000Z"})
        self.assertTrue(encrypted_blob, "accepted quota defer should save encrypted job cache")
        self.assertNotIn(b"PRIVATE SYNTHETIC CACHE VALUE",encrypted_blob)
        self.assertEqual(live_cache_rows,0)


    async def test_reclaimed_job_restores_only_its_archive_then_purges_on_success(self):
        from job_cache_archive import archive_job_cache, job_archive_path, purge_job_cache
        from quota_defer import router_cache_model
        from contextlib import closing
        completed=asyncio.Event()
        result_calls=[]
        job_id="synthetic_reclaimed_job"
        claimed=False
        with tempfile.TemporaryDirectory(prefix="pdftr-restore-archive-") as temp:
            root=Path(temp)
            db=root/"cache.sqlite"
            store=root/"store"
            with closing(sqlite3.connect(db)) as con, con:
                con.execute("CREATE TABLE _translationcache (id INTEGER PRIMARY KEY, translate_engine TEXT, translate_engine_params TEXT, original_text TEXT, translation TEXT, UNIQUE(translate_engine,translate_engine_params,original_text))")
                con.execute("INSERT INTO _translationcache (translate_engine,translate_engine_params,original_text,translation) VALUES (?,?,?,?)",
                            ("openai",json.dumps({"model":router_cache_model(job_id)}),"SYNTHETIC PRIVATE RESTORABLE STRING","復元訳"))
            key="6a"*32
            archive_job_cache(job_id,int(__import__("time").time())+3600,key,db,store)
            purge_job_cache(job_id,db,store,delete_archive=False)
            durable=job_archive_path(job_id,store)
            self.assertTrue(durable.exists())
            class MockClient:
                def __init__(self,*a,**kw): pass
                async def __aenter__(self): return self
                async def __aexit__(self,*a): return None
                async def post(self,url,*,json=None,headers=None,**kw):
                    nonlocal claimed
                    suffix=str(url).split("/agent")[-1]
                    result_calls.append(suffix)
                    if suffix=="/claim":
                        job=None
                        if not claimed:
                            claimed=True
                            job={"id":job_id,"owner_type":"firebase",
                                "created_at":dt.datetime.now(dt.timezone.utc).isoformat(),
                                "claimed_at":"2026-11-24T07:00:00.000Z",
                                "provider_snapshots":[
                                  {"id":"g1","display_name":"Gemini Gateway",
                                   "provider_type":"openai_compatible",
                                   "base_url":"https://pdftr.oligami.workers.dev/internal/gemini/v1",
                                   "model":"gemini-3.1-flash-lite","api_key":"synthetic"}]}
                        return httpx.Response(200,json={"job":job},request=httpx.Request("POST",url))
                    if suffix.endswith(("/succeeded","/failed","/defer")):
                        completed.set()
                    return httpx.Response(200,json={"ok":True},request=httpx.Request("POST",url))
            async def translation_stream(settings,input_path):
                with closing(sqlite3.connect(db)) as con:
                    n=con.execute("SELECT count(*) FROM _translationcache WHERE original_text=?",
                                  ("SYNTHETIC PRIVATE RESTORABLE STRING",)).fetchone()[0]
                self.assertEqual(n,1,"recovered attempt must restore archived translation before engine starts")
                yield {"type":"finish","overall_progress":100,"phase":"completed"}
            with patch.object(main,"ENGINE_CACHE_DB",db),patch.object(main,"JOB_CACHE_ARCHIVE_DIR",store),                 patch.object(main,"OUTPUT_DIR",str(root)),patch.object(main,"LOG_DIR",str(root)),                 patch.object(main,"WAKE_EVENT",asyncio.Event()),                 patch.object(main,"do_translate_async_stream",translation_stream),                 patch.object(main.httpx,"AsyncClient",MockClient),                 patch.dict(os.environ,{"WORKER_API_BASE_URL":"https://worker.example",
                                       "AGENT_TOKEN":"synthetic-agent-token",
                                       "PDFTR_TRANSLATION_CACHE_KEY_HEX":key}):
                task=asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(completed.wait(),timeout=5)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError): await task
                    router.ROUTER_STATES.pop(job_id,None)
            self.assertIn("/jobs/"+job_id+"/succeeded",result_calls)
            self.assertFalse(durable.exists(),"terminal success should purge encrypted archive")
            with closing(sqlite3.connect(db)) as con:
                self.assertEqual(con.execute("SELECT count(*) FROM _translationcache").fetchone()[0],0)

    async def test_deleted_job_scrubs_encrypted_archive_and_plaintext_cache(self):
        from job_cache_archive import archive_job_cache, job_archive_path
        from quota_defer import router_cache_model
        with tempfile.TemporaryDirectory(prefix="pdftr-delete-archive-") as temp:
            root=Path(temp)
            db=root/"cache.sqlite"
            store=root/"store"
            job_id="synthetic_deleted_job"
            with sqlite3.connect(db) as con:
                con.execute("CREATE TABLE _translationcache (id INTEGER PRIMARY KEY, translate_engine TEXT, translate_engine_params TEXT, original_text TEXT, translation TEXT, UNIQUE(translate_engine,translate_engine_params,original_text))")
                con.execute("INSERT INTO _translationcache (translate_engine,translate_engine_params,original_text,translation) VALUES (?,?,?,?)",
                            ("openai",json.dumps({"model":router_cache_model(job_id)}),"SYNTHETIC SENSITIVE STRING","テスト訳"))
            key="6a"*32
            archive_job_cache(job_id,int(__import__("time").time())+900,key,db,store)
            durable=job_archive_path(job_id,store)
            self.assertTrue(durable.is_file())
            with patch.object(main,"ENGINE_CACHE_DB",db),patch.object(main,"JOB_CACHE_ARCHIVE_DIR",store),                 patch.object(main,"UPLOAD_DIR",str(root/"uploads")),patch.object(main,"OUTPUT_DIR",str(root/"outputs")),                 patch.object(main,"WORK_DIR",str(root/"work")),patch.object(main,"LOG_DIR",str(root/"logs")):
                response=await main.delete_job(job_id)
            self.assertEqual(response.status_code,200)
            self.assertFalse(durable.exists())
            with sqlite3.connect(db) as con:
                self.assertEqual(con.execute("SELECT count(*) FROM _translationcache").fetchone()[0],0)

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
