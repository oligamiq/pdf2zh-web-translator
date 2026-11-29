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


def engine_kwargs(settings):
    """Accept the real pinned SettingsModel and the lightweight isolated test stub."""
    if hasattr(settings, "kwargs"):
        return settings.kwargs["translate_engine_settings"]
    value = settings.translate_engine_settings
    return value.model_dump() if hasattr(value, "model_dump") else vars(value)


class AgentQuotaFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_delete_during_upload_blocks_ack_until_writer_exits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            job_id="synthetic_upload_delete"
            entered=asyncio.Event()
            release=asyncio.Event()
            class Input:
                async def stream(self):
                    yield b"%PDF-1.4"
                    entered.set()
                    await release.wait()
                    yield b"late contents"
            with patch.object(main,"UPLOAD_DIR",str(root/"uploads")), \
                 patch.object(main,"OUTPUT_DIR",str(root/"outputs")), \
                 patch.object(main,"WORK_DIR",str(root/"work")), \
                 patch.object(main,"LOG_DIR",str(root/"logs")), \
                 patch.object(main,"purge_job_cache"):
                upload=asyncio.create_task(main.put_input(job_id,Input()))
                try:
                    await asyncio.wait_for(entered.wait(),timeout=2)
                    self.assertFalse((root/"uploads"/job_id/"input.pdf").exists(),
                                     "incomplete input must not be published")
                    deletion=await main.delete_job(job_id)
                    self.assertEqual(deletion.status_code,409)
                    release.set()
                    result=await asyncio.wait_for(upload,timeout=2)
                    self.assertEqual(result.status_code,409)
                    self.assertEqual((await main.delete_job(job_id)).status_code,200)
                    self.assertFalse((root/"uploads"/job_id).exists())
                finally:
                    release.set()
                    if not upload.done():
                        upload.cancel()
                        with contextlib.suppress(asyncio.CancelledError): await upload

    async def test_delayed_upload_cannot_recreate_a_deleted_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            job_id="synthetic_late_upload"
            class Input:
                async def stream(self):
                    yield b"%PDF-1.4 private synthetic"
            with patch.object(main,"UPLOAD_DIR",str(root/"uploads")), \
                 patch.object(main,"OUTPUT_DIR",str(root/"outputs")), \
                 patch.object(main,"WORK_DIR",str(root/"work")), \
                 patch.object(main,"LOG_DIR",str(root/"logs")), \
                 patch.object(main,"purge_job_cache"):
                self.assertEqual((await main.delete_job(job_id)).status_code,200)
                self.assertEqual((await main.put_input(job_id,Input())).status_code,409)
                self.assertFalse((root/"uploads"/job_id).exists())

    async def test_manual_run_cannot_bypass_managed_job_or_deletion_fence(self):
        from fastapi import BackgroundTasks
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            job_id="synthetic_manual_run"
            input_path=root/"uploads"/job_id/"input.pdf"
            input_path.parent.mkdir(parents=True)
            input_path.write_bytes(b"%PDF-1.4")
            with patch.object(main,"UPLOAD_DIR",str(root/"uploads")), \
                 patch.object(main,"OUTPUT_DIR",str(root/"outputs")), \
                 patch.object(main,"WORK_DIR",str(root/"work")), \
                 patch.object(main,"LOG_DIR",str(root/"logs")), \
                 patch.object(main,"purge_job_cache"), \
                 patch.dict(os.environ,{"PC_AGENT_AUTOSTART":"true"}):
                bg=BackgroundTasks()
                response=await main.trigger_run(job_id,bg)
                self.assertEqual(response.status_code,409)
                self.assertEqual(len(bg.tasks),0)
                with patch.dict(os.environ,{"PC_AGENT_AUTOSTART":"false"}):
                    self.assertEqual((await main.delete_job(job_id)).status_code,200)
                    response=await main.trigger_run(job_id,bg)
                    self.assertEqual(response.status_code,409)
                    self.assertEqual(len(bg.tasks),0)

    async def test_manual_run_registers_writer_before_background_task(self):
        from fastapi import BackgroundTasks
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            job_id="synthetic_manual_registered"
            input_path=root/"uploads"/job_id/"input.pdf"
            input_path.parent.mkdir(parents=True)
            input_path.write_bytes(b"%PDF-1.4")
            with patch.object(main,"UPLOAD_DIR",str(root/"uploads")), \
                 patch.object(main,"OUTPUT_DIR",str(root/"outputs")), \
                 patch.object(main,"WORK_DIR",str(root/"work")), \
                 patch.object(main,"LOG_DIR",str(root/"logs")), \
                 patch.object(main,"purge_job_cache"), \
                 patch.object(main,"run_job",new_callable=__import__("unittest.mock",fromlist=["AsyncMock"]).AsyncMock) as run, \
                 patch.dict(os.environ,{"PC_AGENT_AUTOSTART":"false"}):
                bg=BackgroundTasks()
                self.assertEqual((await main.trigger_run(job_id,bg)).status_code,202)
                self.assertIn(job_id,main.ACTIVE_JOB_IDS)
                main.CANCEL_REQUESTED.add(job_id)
                try:
                    await bg()
                    run.assert_not_awaited()
                    self.assertNotIn(job_id,main.ACTIVE_JOB_IDS)
                    self.assertFalse(input_path.exists())
                finally:
                    main.ACTIVE_JOB_IDS.discard(job_id)
                    main.ACTIVE_JOB_DONE.pop(job_id,None)
                    main.CANCEL_REQUESTED.discard(job_id)

    async def test_killed_upload_process_recovers_and_fences_late_replay(self):
        import subprocess
        import select
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            code=(
                "import asyncio,sys,types; from pathlib import Path\n"
                "sys.path.insert(0,sys.argv[1]); root=Path(sys.argv[2])\n"
                "pkg=types.ModuleType('pdf2zh_next'); high=types.ModuleType('pdf2zh_next.high_level')\n"
                "high.SettingsModel=lambda **kw: None; high.do_translate_async_stream=lambda *a: None\n"
                "sys.modules['pdf2zh_next']=pkg; sys.modules['pdf2zh_next.high_level']=high\n"
                "import main\n"
                "main.UPLOAD_DIR=str(root/'uploads'); main.OUTPUT_DIR=str(root/'outputs')\n"
                "main.WORK_DIR=str(root/'work'); main.LOG_DIR=str(root/'logs')\n"
                "main.ENGINE_CACHE_DB=root/'cache.db'; main.JOB_CACHE_ARCHIVE_DIR=root/'archives'\n"
                "class Input:\n"
                " async def stream(self):\n"
                "  yield b'%PDF-1.4 synthetic'\n"
                "  if sys.argv[3]=='crash':\n"
                "   print('upload-in-flight',flush=True); await asyncio.Event().wait()\n"
                "async def run():\n"
                " if sys.argv[3]=='crash': await main.put_input('synthetic_crash',Input())\n"
                " elif sys.argv[3]=='cleanup': print((await main.delete_job('synthetic_crash')).status_code)\n"
                " else: print((await main.put_input('synthetic_crash',Input())).status_code)\n"
                "asyncio.run(run())\n"
            )
            base=[sys.executable,"-u","-c",code,str(Path(main.__file__).parent),tmp]
            child=subprocess.Popen(base+["crash"],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                ready,_,_=select.select([child.stdout],[],[],5)
                self.assertTrue(ready,"child did not reach interrupted-upload point")
                self.assertEqual(child.stdout.readline().strip(),"upload-in-flight")
                self.assertTrue((root/"uploads"/"synthetic_crash"/".input.part").exists())
                self.assertFalse((root/"uploads"/"synthetic_crash"/"input.pdf").exists())
                child.kill()
                child.wait(timeout=5)
            finally:
                if child.poll() is None: child.kill()
                child.communicate(timeout=5)
            cleanup=subprocess.run(base+["cleanup"],capture_output=True,text=True,timeout=5)
            self.assertEqual(cleanup.returncode,0,cleanup.stderr)
            self.assertEqual(cleanup.stdout.strip(),"200")
            replay=subprocess.run(base+["replay"],capture_output=True,text=True,timeout=5)
            self.assertEqual(replay.returncode,0,replay.stderr)
            self.assertEqual(replay.stdout.strip(),"409")
            self.assertFalse((root/"uploads"/"synthetic_crash").exists())

    async def test_pc_writer_lock_rejects_second_process_on_same_storage(self):
        import subprocess
        import fcntl
        with tempfile.TemporaryDirectory() as tmp:
            fd=main.acquire_pc_writer_lock(tmp)
            try:
                lock_path=Path(tmp)/".pc-api-writer.lock"
                probe=subprocess.run([sys.executable,"-c",
                    "import fcntl,sys; f=open(sys.argv[1], 'a'); fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)",
                    str(lock_path)], capture_output=True, text=True, timeout=5)
                self.assertNotEqual(probe.returncode,0)
                self.assertIn("BlockingIOError",probe.stderr)
                with self.assertRaises(RuntimeError):
                    main.acquire_pc_writer_lock(tmp)
            finally:
                os.close(fd)
            replacement=main.acquire_pc_writer_lock(tmp)
            os.close(replacement)

    async def test_agent_reconciles_deletions_before_claim_after_restart(self):
        calls = []
        finished = asyncio.Event()
        class MockClient:
            def __init__(self, *a, **kw): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return None
            async def post(self, url, *, json=None, headers=None, **kw):
                calls.append((url.rsplit("/agent", 1)[-1], json))
                if url.endswith("/claim"):
                    finished.set()
                    return httpx.Response(200, json={"job": None})
                return httpx.Response(200, json={"finalized": 1, "next_cursor": ""})
        with patch.object(main.httpx, "AsyncClient", MockClient), \
             patch.object(main, "WAKE_EVENT", asyncio.Event()), \
             patch.object(main, "scrub_stale_router_cache"), \
             patch.object(main, "sweep_expired_archives"), \
             patch.dict(os.environ, {"WORKER_API_BASE_URL":"https://worker.example",
                                    "AGENT_TOKEN":"test-token", "WORKER_ID":"agent-a"}):
            task = asyncio.create_task(main.agent_loop())
            try:
                await asyncio.wait_for(finished.wait(), timeout=2)
                self.assertEqual(calls[0], ("/reconcile-deletions", {"worker_id":"agent-a", "cursor":""}))
                self.assertEqual(calls[1][0], "/claim")
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError): await task

    async def test_delete_fails_closed_if_directory_cannot_be_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            job_id="synthetic_denied"
            job_dir=root/"uploads"/job_id
            job_dir.mkdir(parents=True)
            (job_dir/"input.pdf").write_bytes(b"synthetic")
            def denied(path, ignore_errors=False):
                if not ignore_errors:
                    raise PermissionError("synthetic denied")
            with patch.object(main,"UPLOAD_DIR",str(root/"uploads")), \
                 patch.object(main,"OUTPUT_DIR",str(root/"outputs")), \
                 patch.object(main,"WORK_DIR",str(root/"work")), \
                 patch.object(main,"LOG_DIR",str(root/"logs")), \
                 patch.object(main,"purge_job_cache"), \
                 patch.object(main.shutil,"rmtree",side_effect=denied):
                res=await main.delete_job(job_id)
                self.assertEqual(res.status_code,503)
                self.assertTrue(job_dir.exists())

    async def test_delete_during_inflight_claim_does_not_acknowledge(self):
        with patch.object(main,"CLAIM_IN_FLIGHT",True,create=True), \
             patch.object(main,"purge_job_cache") as purge:
            job_id="synthetic_claim_race"
            try:
                res=await main.delete_job(job_id)
                self.assertEqual(res.status_code,409)
                purge.assert_not_called()
                self.assertIn(job_id,main.CANCEL_REQUESTED)
            finally:
                main.CANCEL_REQUESTED.discard(job_id)

    async def test_agent_defers_quota_job_without_trying_other_translation_engine(self):
        terminal_event = asyncio.Event()
        records = []
        claimed = False
        engine_calls = []
        native_stopped = asyncio.Event()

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
            engine = engine_kwargs(settings)["translate_engine_type"]
            engine_calls.append(engine)
            if engine == "OpenAICompatible":
                from hashlib import sha256
                expected="route-"+sha256("synthetic_quota_job".encode()).hexdigest()[:14]
                self.assertEqual(engine_kwargs(settings)["openai_compatible_model"],expected)
                router.ROUTER_STATES["synthetic_quota_job"]["quota_defer_seconds"] = 900
                with sqlite3.connect(cache_db) as database:
                    database.execute("INSERT INTO _translationcache (translate_engine, translate_engine_params, original_text, translation) VALUES (?,?,?,?)", (
                        "openai", json.dumps({"model": __import__("quota_defer").router_cache_model("synthetic_quota_job")}),
                        "PRIVATE SYNTHETIC CACHE VALUE", "日本語キャッシュ"
                    ))
                try:
                    yield {"type": "progress_update", "overall_progress": 37, "phase": "processing"}
                    # The native library can retry 429 a hundred times without
                    # another progress event. Do not depend on eventual finish.
                    signal=router.ROUTER_STATES["synthetic_quota_job"].get("quota_defer_event")
                    if signal is not None: signal.set()
                    await asyncio.Event().wait()
                finally:
                    native_stopped.set()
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
                    self.assertTrue(native_stopped.is_set(), "defer before native writer shutdown")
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
            # This test verifies encrypted cache lifecycle, not PDF output;
            # it deliberately supplies no PDF in its synthetic finish event.
            with patch.object(main,"validate_translation_language"), patch.object(main,"ENGINE_CACHE_DB",db),patch.object(main,"JOB_CACHE_ARCHIVE_DIR",store),                 patch.object(main,"OUTPUT_DIR",str(root)),patch.object(main,"LOG_DIR",str(root)),                 patch.object(main,"WAKE_EVENT",asyncio.Event()),                 patch.object(main,"do_translate_async_stream",translation_stream),                 patch.object(main.httpx,"AsyncClient",MockClient),                 patch.dict(os.environ,{"WORKER_API_BASE_URL":"https://worker.example",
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

    async def test_active_job_delete_refuses_ack_and_requests_cancellation(self):
        job_id="synthetic_delete_during_translation"
        from job_cache_archive import job_archive_path
        with tempfile.TemporaryDirectory(prefix="pdftr-delete-active-") as tmp:
            root=Path(tmp)
            db=root/"cache.sqlite"
            store=root/"archives"
            with sqlite3.connect(db) as con:
                con.execute("CREATE TABLE _translationcache (id INTEGER PRIMARY KEY, translate_engine TEXT, translate_engine_params TEXT, original_text TEXT, translation TEXT)")
            original=root/"uploads"/job_id/"input.pdf"
            original.parent.mkdir(parents=True)
            original.write_bytes(b"fake synthetic pdf")
            with patch.object(main,"ENGINE_CACHE_DB",db),patch.object(main,"JOB_CACHE_ARCHIVE_DIR",store), \
                 patch.object(main,"UPLOAD_DIR",str(root/"uploads")),patch.object(main,"OUTPUT_DIR",str(root/"outputs")), \
                 patch.object(main,"WORK_DIR",str(root/"work")),patch.object(main,"LOG_DIR",str(root/"logs")):
                main.ACTIVE_JOB_IDS.add(job_id)
                try:
                    response=await main.delete_job(job_id)
                    self.assertEqual(response.status_code,409)
                    self.assertIn(job_id,main.CANCEL_REQUESTED)
                    self.assertTrue(original.exists(),"active job must not be acknowledged as deleted")
                finally:
                    main.ACTIVE_JOB_IDS.discard(job_id)
                    main.CANCEL_REQUESTED.discard(job_id)

    async def test_delete_during_real_agent_stream_cancels_then_erases(self):
        job_id="synthetic_cancel_stream_job"
        entered=asyncio.Event()
        may_continue=asyncio.Event()
        claims=0
        calls=[]
        async def stream(settings,input_path):
            entered.set()
            yield {"type":"progress_update","overall_progress":50,"phase":"processing"}
            await may_continue.wait()
            # A running translator can still deliver an event after delete was requested.
            yield {"type":"finish","overall_progress":100,"phase":"completed"}
        class MockClient:
            def __init__(self,*a,**kw): pass
            async def __aenter__(self): return self
            async def __aexit__(self,*a): return None
            async def post(self,url,*,json=None,headers=None,**kw):
                nonlocal claims
                suffix=str(url).split("/agent")[-1]
                calls.append(suffix)
                if suffix=="/claim":
                    claims+=1
                    job={"id":job_id,"owner_type":"firebase","created_at":dt.datetime.now(dt.timezone.utc).isoformat(),
                        "claimed_at":"2026-11-24T07:00:00.000Z",
                        "provider_snapshots":[{"id":"g1","provider_type":"openai_compatible",
                           "display_name":"Gemini Gateway","base_url":"https://pdftr.oligami.workers.dev/internal/gemini/v1",
                           "model":"gemini-3.1-flash-lite","api_key":"synthetic"}]} if claims==1 else None
                    return httpx.Response(200,json={"job":job},request=httpx.Request("POST",url))
                return httpx.Response(200,json={"ok":True},request=httpx.Request("POST",url))
        with tempfile.TemporaryDirectory(prefix="pdftr-delete-stream-") as tmp:
            root=Path(tmp)
            db=root/"cache.sqlite"
            with sqlite3.connect(db) as con:
                con.execute("CREATE TABLE _translationcache (id INTEGER PRIMARY KEY,translate_engine TEXT,translate_engine_params TEXT,original_text TEXT,translation TEXT)")
            input_pdf=root/"uploads"/job_id/"input.pdf"
            input_pdf.parent.mkdir(parents=True)
            (root/"logs").mkdir()
            input_pdf.write_bytes(b"synthetic PDF file")
            with patch.object(main,"ENGINE_CACHE_DB",db),patch.object(main,"JOB_CACHE_ARCHIVE_DIR",root/"archives"), \
                 patch.object(main,"UPLOAD_DIR",str(root/"uploads")),patch.object(main,"OUTPUT_DIR",str(root/"outputs")), \
                 patch.object(main,"WORK_DIR",str(root/"work")),patch.object(main,"LOG_DIR",str(root/"logs")), \
                 patch.object(main,"WAKE_EVENT",asyncio.Event()),patch.object(main,"do_translate_async_stream",stream), \
                 patch.object(main.httpx,"AsyncClient",MockClient), \
                 patch.dict(os.environ,{"WORKER_API_BASE_URL":"https://worker.example","AGENT_TOKEN":"synthetic-token"}):
                task=asyncio.create_task(main.agent_loop())
                deleting=None
                try:
                    await asyncio.wait_for(entered.wait(),timeout=3)
                    self.assertIn(job_id,main.ACTIVE_JOB_IDS)
                    deleting=asyncio.create_task(main.delete_job(job_id))
                    await asyncio.sleep(0)
                    self.assertFalse(deleting.done())
                    self.assertTrue(input_pdf.exists())
                    self.assertIn(job_id,main.CANCEL_REQUESTED)
                    # Simulate a remote deletion HTTP request that times out
                    # while the translator still owns the job. The cancel
                    # request has already been registered in PC memory.
                    deleting.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await deleting
                    may_continue.set()
                    async def await_stop():
                        while job_id in main.ACTIVE_JOB_IDS:
                            await asyncio.sleep(0.01)
                    await asyncio.wait_for(await_stop(),timeout=5)
                    self.assertFalse(input_pdf.exists(),"PC must self-clean even if remote DELETE disconnected")
                    self.assertNotIn(job_id,main.ACTIVE_JOB_IDS)
                    self.assertIn("/jobs/"+job_id+"/failed",calls)
                    self.assertNotIn("/jobs/"+job_id+"/succeeded",calls)
                finally:
                    may_continue.set()
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError): await task
                    if deleting is not None and not deleting.done(): deleting.cancel()
                    main.ACTIVE_JOB_IDS.discard(job_id)
                    main.ACTIVE_JOB_DONE.pop(job_id,None)
                    main.CANCEL_REQUESTED.discard(job_id)
                    router.ROUTER_STATES.pop(job_id,None)

    async def test_delete_waits_for_cancellation_completion_before_ack(self):
        job_id="synthetic_delete_waits_for_exit"
        with tempfile.TemporaryDirectory(prefix="pdftr-delete-wait-") as temp:
            root=Path(temp)
            archive=root/"archive"
            db=root/"cache.sqlite"
            with sqlite3.connect(db) as con:
                con.execute("CREATE TABLE _translationcache (id INTEGER PRIMARY KEY, translate_engine TEXT, translate_engine_params TEXT, original_text TEXT, translation TEXT)")
            home=root/"uploads"/job_id
            home.mkdir(parents=True)
            (home/"input.pdf").write_bytes(b"synthetic placeholder")
            completed=asyncio.Event()
            with patch.object(main,"ENGINE_CACHE_DB",db), patch.object(main,"JOB_CACHE_ARCHIVE_DIR",archive), \
                 patch.object(main,"UPLOAD_DIR",str(root/"uploads")),patch.object(main,"OUTPUT_DIR",str(root/"outputs")), \
                 patch.object(main,"WORK_DIR",str(root/"work")),patch.object(main,"LOG_DIR",str(root/"logs")):
                main.ACTIVE_JOB_IDS.add(job_id)
                main.ACTIVE_JOB_DONE[job_id]=completed
                try:
                    deleting=asyncio.create_task(main.delete_job(job_id))
                    await asyncio.sleep(0)
                    self.assertFalse(deleting.done(),"must not report deletion while writer active")
                    self.assertIn(job_id,main.CANCEL_REQUESTED)
                    self.assertTrue((home/"input.pdf").exists())
                    main.ACTIVE_JOB_IDS.discard(job_id)
                    completed.set()
                    response=await asyncio.wait_for(deleting,timeout=2)
                    self.assertEqual(response.status_code,200)
                    self.assertFalse(home.exists())
                finally:
                    if not deleting.done():deleting.cancel()
                    main.ACTIVE_JOB_IDS.discard(job_id)
                    main.ACTIVE_JOB_DONE.pop(job_id,None)
                    main.CANCEL_REQUESTED.discard(job_id)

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
            engine_calls.append(engine_kwargs(settings)["translate_engine_type"])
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


    async def test_crash_after_finish_does_not_publish_completed_progress(self):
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
                            "id":"synthetic_crashed_after_finish_job",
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
            engine_calls.append(engine_kwargs(settings)["translate_engine_type"])
            yield {"type":"progress_update","overall_progress":80,"phase":"processing"}
            yield {"type":"finish","overall_progress":100,"phase":"completed"}
            raise RuntimeError("native child crashed before shutdown")
        with tempfile.TemporaryDirectory(prefix="pdftr-partial-gemini-agent-") as tmp:
            with patch.object(main,"OUTPUT_DIR",tmp),patch.object(main,"LOG_DIR",tmp),                 patch.object(main,"WAKE_EVENT",asyncio.Event()),                 patch.object(main,"do_translate_async_stream",translation_stream),                 patch.object(main.httpx,"AsyncClient",MockClient),                 patch.dict(os.environ,{"WORKER_API_BASE_URL":"https://worker.example","AGENT_TOKEN":"synthetic-token"}):
                task=asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(terminal_event.wait(),timeout=4)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError): await task
                    router.ROUTER_STATES.pop("synthetic_crashed_after_finish_job",None)
        self.assertEqual(engine_calls,["OpenAICompatible"])
        self.assertIn("/jobs/synthetic_crashed_after_finish_job/failed",[name for name,_ in requests])
        self.assertNotIn("/jobs/synthetic_crashed_after_finish_job/succeeded",[name for name,_ in requests])
        self.assertNotIn("/jobs/synthetic_crashed_after_finish_job/defer",[name for name,_ in requests])
        progress=[body for name,body in requests if name=="/jobs/synthetic_crashed_after_finish_job/progress"]
        self.assertTrue(progress)
        self.assertFalse(any(body.get("progress_phase")=="completed" or
                             body.get("progress_percent")==100 for body in progress),
                         "A finish event before process exit must not publish completed progress")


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
