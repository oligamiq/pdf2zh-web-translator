"""Agent-level regression for already translated PDF (no provider fallback)."""
import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
import pymupdf

from test_agent_quota_integration import main


class TranslatedPDFPreflightAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_marked_pdf_fails_once_with_visible_reason_before_provider_attempt(self):
        job_id = "synthetic_babeldoc_translated_input"
        done = asyncio.Event()
        payloads = []
        provider_stream_calls = []
        claims = 0

        class MockClient:
            def __init__(self, *a, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def post(self, url, *, json=None, headers=None, **kw):
                nonlocal claims
                suffix = str(url).split("/agent")[-1]
                payloads.append((suffix, json))
                if suffix == "/claim":
                    claims += 1
                    if claims == 1:
                        j = {
                            "id": job_id,
                            "owner_type": "firebase",
                            "created_at": "2026-11-29T09:00:00Z",
                            "claimed_at": "2026-11-29T09:00:00Z",
                            "lang_in": "en",
                            "lang_out": "ja",
                            "provider_snapshots": [
                                {
                                    "id": "gem",
                                    "display_name": "Gemini Gateway",
                                    "provider_type": "openai_compatible",
                                    "model": "test-gemini",
                                    "api_key": "dummy",
                                },
                                {
                                    "id": "si",
                                    "display_name": "SiliconFlow Free",
                                    "provider_type": "siliconflow_free",
                                    "model": "test-si",
                                    "api_key": "dummy",
                                },
                            ],
                        }
                        return httpx.Response(200, json={"job": j}, request=httpx.Request("POST", url))
                    return httpx.Response(200, json={"job": None}, request=httpx.Request("POST", url))
                if suffix.endswith("/progress") and json and json.get("status") == "failed":
                    done.set()
                if suffix.endswith("/failed"):
                    done.set()
                return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

        async def forbid_translator(settings, input_path):
            provider_stream_calls.append(str(input_path))
            raise RuntimeError("TEST_FAILURE: translation should never start")
            yield  # pragma: no cover

        with TemporaryDirectory(prefix="pdftr-preflight-agent-") as folder:
            root = Path(folder)
            input_path = root / "uploads" / job_id / "input.pdf"
            input_path.parent.mkdir(parents=True)
            (root / "logs").mkdir(parents=True)
            pdf = pymupdf.open()
            pdf.new_page().insert_text((50, 50), "This was already translated.")
            pdf.set_metadata({
                "producer": "BabelDOCv0.7.1_Translation_generated_by_AI,please_carefully_discern"
            })
            pdf.save(input_path)
            pdf.close()

            with patch.object(main, "UPLOAD_DIR", str(root / "uploads")), \
                 patch.object(main, "OUTPUT_DIR", str(root / "outputs")), \
                 patch.object(main, "WORK_DIR", str(root / "work")), \
                 patch.object(main, "LOG_DIR", str(root / "logs")), \
                 patch.object(main, "ENGINE_CACHE_DB", str(root / "cache.db")), \
                 patch.object(main, "JOB_CACHE_ARCHIVE_DIR", str(root / "archives")), \
                 patch.object(main, "WAKE_EVENT", asyncio.Event()), \
                 patch.object(main, "do_translate_async_stream", forbid_translator), \
                 patch.object(main.httpx, "AsyncClient", MockClient), \
                 patch.object(main, "scrub_stale_router_cache", return_value=0), \
                 patch.object(main, "sweep_expired_archives"), \
                 patch.dict(os.environ, {
                     "WORKER_API_BASE_URL": "https://worker.example",
                     "AGENT_TOKEN": "synthetic",
                 }):
                task = asyncio.create_task(main.agent_loop())
                try:
                    await asyncio.wait_for(done.wait(), timeout=6)
                finally:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
                    main.ACTIVE_JOB_IDS.discard(job_id)
                    main.ACTIVE_JOB_DONE.pop(job_id, None)
                    main.CANCEL_REQUESTED.discard(job_id)
                    main.ROUTER_STATES.pop(job_id, None)

            self.assertEqual(provider_stream_calls, [], "provider attempted despite nonrecoverable input")
            self.assertEqual(
                [s for s, _ in payloads if s.endswith("/attempts")], [],
                "do not mislabel invalid input as provider failure",
            )
            failed = [
                p for s, p in payloads
                if s.endswith("/progress") and p and p.get("status") == "failed"
            ]
            self.assertEqual(len(failed), 1)
            self.assertIn("元の未翻訳PDF", failed[0]["error_message"])
            self.assertNotEqual(failed[0]["progress_percent"], 100)
            self.assertTrue((root / "logs" / f"{job_id}.log").is_file())
            events = [
                json.loads(line) for line
                in (root / "logs" / f"{job_id}.log").read_text("utf-8").splitlines()
            ]
            self.assertEqual(events[0]["code"], "already_translated_pdf")


if __name__ == "__main__":
    unittest.main()
