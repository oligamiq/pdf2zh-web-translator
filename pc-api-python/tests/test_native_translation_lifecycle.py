import asyncio
import contextlib
import multiprocessing
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

class NativeTranslationLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_waits_for_inner_subprocess_generator_finalizer(self):
        from native_translation_lifecycle import managed_translation_stream
        ended = asyncio.Event()
        async def native(settings, path):
            try:
                yield {"type":"progress_update"}
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0.01)
                ended.set()
        settings = types.SimpleNamespace(validate_settings=lambda:None, basic=types.SimpleNamespace(debug=False))
        high = types.ModuleType("pdf2zh_next.high_level")
        high._translate_in_subprocess = native
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"pdf2zh_next.high_level":high}):
            path=Path(tmp)/"input.pdf"
            path.write_bytes(b"synthetic")
            with self.assertRaisesRegex(RuntimeError,"cancel"):
                async with contextlib.aclosing(managed_translation_stream(settings,path)) as stream:
                    async for event in stream:
                        raise RuntimeError("cancel")
            self.assertTrue(ended.is_set(), "deletion must wait for actual inner generator finalization")

    async def test_finish_does_not_hide_subprocess_failure_after_finish(self):
        from native_translation_lifecycle import managed_translation_stream
        async def native(settings,path):
            yield {"type":"finish"}
            raise RuntimeError("native process crashed after finish")
        settings=types.SimpleNamespace(validate_settings=lambda:None,basic=types.SimpleNamespace(debug=False))
        high=types.ModuleType("pdf2zh_next.high_level")
        high._translate_in_subprocess=native
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules,{"pdf2zh_next.high_level":high}):
            path=Path(tmp)/"input.pdf"
            path.write_bytes(b"synthetic")
            with self.assertRaisesRegex(RuntimeError,"crashed after finish"):
                async with contextlib.aclosing(managed_translation_stream(settings,path)) as stream:
                    async for event in stream:
                        self.assertEqual(event["type"],"finish")

    async def test_delete_never_acknowledges_live_native_child(self):
        # main is initialized by the agent integration test module's synthetic import.
        import test_agent_quota_integration
        main=test_agent_quota_integration.main
        ctx=multiprocessing.get_context("fork")
        child=ctx.Process(target=__import__("time").sleep,args=(30,))
        child.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                job="synthetic_native_child"
                path=root/"uploads"/job/"input.pdf"
                path.parent.mkdir(parents=True)
                path.write_bytes(b"synthetic")
                with patch.object(main,"UPLOAD_DIR",str(root/"uploads")),patch.object(main,"OUTPUT_DIR",str(root/"outputs")),patch.object(main,"WORK_DIR",str(root/"work")),patch.object(main,"LOG_DIR",str(root/"logs")),patch.object(main,"purge_job_cache"):
                    self.assertEqual((await main.delete_job(job)).status_code,409)
                    self.assertTrue(path.exists())
                    child.terminate()
                    child.join(3)
                    self.assertFalse(child.is_alive())
                    self.assertEqual((await main.delete_job(job)).status_code,200)
                    self.assertFalse(path.exists())
        finally:
            if child.is_alive(): child.kill()
            child.join(3)
