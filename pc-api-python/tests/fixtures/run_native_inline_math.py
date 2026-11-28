#!/usr/bin/env python3
"""Run the real pinned pdf2zh-next native subprocess translation engine.

Translation requests must go to a same-container loopback mock; external
network is disabled at Docker's network boundary.
"""
import asyncio
import json
import os
from pathlib import Path
import sys
from contextlib import aclosing

sys.path.insert(0, "/app")
os.environ.setdefault("HOME", "/work")
os.environ.setdefault("XDG_CACHE_HOME", "/work/.cache")
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

from pdf2zh_next.high_level import SettingsModel
from native_translation_lifecycle import managed_translation_stream, native_writer_active

ROOT = Path("/work")

async def check_translation():
    output = ROOT / os.environ.get("PDFTR_TEST_OUTPUT", "out-pdf2zh-mock")
    input_pdf = ROOT / os.environ.get("PDFTR_TEST_INPUT", "source-page-2.pdf")
    if not input_pdf.is_file():
        raise FileNotFoundError(input_pdf)
    if output.exists() and any(output.rglob("*.pdf")):
        raise RuntimeError(f"Existing test PDFs detected in {output}; use a fresh output directory")
    output.mkdir(exist_ok=True, parents=True)
    config = SettingsModel(
        basic={"debug": False},
        translation={
            "lang_in": "en", "lang_out": "ja",
            "output": str(output), "pool_max_workers": 1,
            "term_pool_max_workers": 1,
            "no_auto_extract_glossary": True,
            "ignore_cache": True,
        },
        pdf={
            "watermark_output_mode": "no_watermark",
            "skip_scanned_detection": True,
        },
        translate_engine_settings={
            "translate_engine_type": "OpenAICompatible",
            "openai_compatible_model": "offline-mock",
            "openai_compatible_base_url": "http://127.0.0.1:18111/v1",
            "openai_compatible_api_key": "dummy",
        },
    )
    config.validate_settings()
    print("PDF2ZH_NATIVE_ENGINE_VALIDATED", flush=True)
    print("PDF2ZH_NATIVE_OUTPUT", output, flush=True)
    print("PDF2ZH_NATIVE_CHILD_BEFORE", native_writer_active(), flush=True)
    n = 0
    async with aclosing(managed_translation_stream(config, input_pdf)) as events:
        async for ev in events:
            n += 1
            if n <= 15 or n % 20 == 0:
                print("ENGINE_EVENT", n, str(ev)[:160], flush=True)
    print("PDF2ZH_NATIVE_EVENTS", n, flush=True)
    print("PDF2ZH_NATIVE_CHILD_AFTER", native_writer_active(), flush=True)
    files = list(output.rglob("*.pdf"))
    print("NATIVE_PDFS",[(str(p),p.stat().st_size) for p in files],flush=True)
    assert files and all(p.stat().st_size > 20000 for p in files), "No output PDF"
    assert not native_writer_active(), "Translation child leaked"

if __name__ == "__main__":
    asyncio.run(check_translation())
