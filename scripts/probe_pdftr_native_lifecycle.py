"""Pinned pdf2zh-next IPC lifecycle probe, synthetic child target only.

Run in an isolated environment with PDFTR's pinned dependencies. No PDF
parsing, provider calls, production files, or credentials.
"""
import asyncio
from contextlib import aclosing
import importlib.metadata
import multiprocessing
import os
from pathlib import Path
import signal
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pc-api-python"))
from native_translation_lifecycle import managed_translation_stream
from pdf2zh_next import high_level


def child_cancel(settings, file, progress, cancel, logs):
    progress.send({"type": "progress_update"})
    cancel.recv()
    (file.parent / "stopped").write_text("cancel received")
    progress.send(None)
    logs.put(None)


def child_finish(settings, file, progress, cancel, logs):
    progress.send({"type": "finish"})
    time.sleep(0.2)
    (file.parent / "stopped").write_text("finalized")
    progress.send(None)
    logs.put(None)


def child_crash(settings, file, progress, cancel, logs):
    progress.send({"type": "finish"})
    time.sleep(0.2)
    os.kill(os.getpid(), signal.SIGKILL)


async def run():
    assert importlib.metadata.version("pdf2zh-next") == "2.10.2"
    assert importlib.metadata.version("babeldoc") == "0.7.1"
    assert multiprocessing.get_start_method() == "fork"
    settings = SimpleNamespace(validate_settings=lambda: None, basic=SimpleNamespace(debug=False))
    with tempfile.TemporaryDirectory(prefix="pdftr-native-ipc-probe-") as temp:
        file = Path(temp) / "synthetic.pdf"
        file.write_bytes(b"synthetic probe; not a real PDF")
        for target in (child_cancel, child_finish, child_crash):
            marker = file.parent / "stopped"
            marker.unlink(missing_ok=True)
            started = time.monotonic()
            async def consume():
                async with aclosing(managed_translation_stream(settings, file)) as events:
                    async for event in events:
                        if target is child_cancel:
                            break
            try:
                with patch.object(high_level, "_translate_wrapper", target):
                    await asyncio.wait_for(consume(), 10)
            except RuntimeError as exc:
                assert target is child_crash, repr(exc)
                assert "native" in str(exc).lower() or "crash" in str(exc).lower(), repr(exc)
            else:
                assert target is not child_crash, "crashed child incorrectly succeeded"
                assert marker.is_file(), "stream returned before child finalization"
            assert not multiprocessing.active_children(), "child survived"
            print(target.__name__, "PASS", round(time.monotonic()-started, 2), "s", flush=True)


if __name__ == "__main__":
    asyncio.run(run())
