"""A real agent finish event must not publish a Japanese PDF with Chinese terms."""
import asyncio
import contextlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
import pymupdf
from test_agent_quota_integration import main


def create_pdf(path, text):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 70), text, fontname="china-s", fontsize=12)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()


class JapaneseLanguageAgentGateTests(unittest.IsolatedAsyncioTestCase):
    async def test_chinese_glossary_attempt_fails_instead_of_succeeding(self):
        job_id = "synthetic_chinese_glossary"
        claimed = False
        terminal = asyncio.Event()
        calls = []

        class MockClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def post(self, url, *, json=None, headers=None, **kwargs):
                nonlocal claimed
                suffix = str(url).split("/agent")[-1]
                calls.append((suffix, json))
                if suffix == "/claim":
                    job = None
                    if not claimed:
                        claimed = True
                        job = {
                            "id": job_id,
                            "claimed_at": "2026-11-29T13:00:00Z",
                            "owner_type": "firebase",
                            "lang_in": "en",
                            "lang_out": "ja",
                            "provider_snapshots": [{
                                "id": "sf1",
                                "display_name": "SiliconFlow Free",
                                "provider_type": "siliconflow_free",
                                "model": "synthetic-free",
                            }],
                        }
                    return httpx.Response(200, json={"job": job}, request=httpx.Request("POST", url))
                if suffix.endswith(("/succeeded", "/failed", "/defer")):
                    terminal.set()
                return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

        with TemporaryDirectory(prefix="pdftr-ja-agent-") as tmp:
            root = Path(tmp)
            (root / "logs").mkdir(parents=True)
            source = root / "uploads" / job_id / "input.pdf"
            create_pdf(source, "The signal propagation constant")
            async def fake_stream(settings, input_path):
                self.assertEqual(str(input_path), str(source))
                result = root / "outputs" / job_id
                # Only shared Han characters: the old handwritten-only script
                # guard accepted both of these Chinese technical phrases.
                create_pdf(result / "input.no_watermark.ja.mono.pdf", "測定参数です")
                (result / "input.no_watermark.ja.glossary.csv").write_text(
                    "source,target,tgt_lng\nreflection coefficient,反射系数,\n",
                    encoding="utf-8",
                )
                yield {"type": "finish", "overall_progress": 100, "phase": "completed"}

            with patch.object(main, "UPLOAD_DIR", str(root / "uploads")), \
                 patch.object(main, "OUTPUT_DIR", str(root / "outputs")), \
                 patch.object(main, "WORK_DIR", str(root / "work")), \
                 patch.object(main, "LOG_DIR", str(root / "logs")), \
                 patch.object(main, "WAKE_EVENT", asyncio.Event()), \
                 patch.object(main, "do_translate_async_stream", fake_stream), \
                 patch.object(main.httpx, "AsyncClient", MockClient), \
                 patch.object(main, "purge_job_cache"), \
                 patch.object(main, "scrub_stale_router_cache"), \
                 patch.object(main, "sweep_expired_archives"), \
                 patch.dict(os.environ, {
                     "WORKER_API_BASE_URL": "https://worker.example",
                     "AGENT_TOKEN": "synthetic-token",
                     "PDFTR_TRANSLATION_CACHE_KEY_HEX": "",
                 }):
                task = asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(terminal.wait(), timeout=8)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task

        statuses = [name for name, _ in calls]
        self.assertIn(f"/jobs/{job_id}/failed", statuses)
        self.assertNotIn(f"/jobs/{job_id}/succeeded", statuses)
        self.assertFalse(any(
            body.get("progress_percent") == 100
            for name, body in calls
            if name == f"/jobs/{job_id}/progress" and isinstance(body, dict)
        ))


if __name__ == "__main__":
    unittest.main()
