"""Lifecycle adapter for the pinned pdf2zh-next 2.10.2 subprocess engine.

The public generator can break at 'finish' without awaiting its inner
generator's finalizer. Consume the subprocess stream directly and await
closure before declaring the writer finished. Never enable debug mode,
which runs BabelDOC in the PC API process instead of a child.
"""
import asyncio
from contextlib import aclosing, suppress
import multiprocessing
from pathlib import Path


def native_writer_active() -> bool:
    # The PC API is a single-writer process. Be conservative if any
    # multiprocessing child remains; do not delete or claim another job.
    return bool(multiprocessing.active_children())


async def managed_translation_stream(settings, file):
    from pdf2zh_next.high_level import _translate_in_subprocess

    settings.validate_settings()
    if settings.basic.debug:
        raise RuntimeError("In-process native translation is not supported")
    file = Path(file)
    if not file.is_file():
        raise FileNotFoundError(file)
    if native_writer_active():
        raise RuntimeError("Previous native translation process still active")
    try:
        async with aclosing(_translate_in_subprocess(settings, file)) as events:
            while True:
                pending = asyncio.create_task(anext(events))
                try:
                    # The upstream parent retains its own progress-pipe write
                    # end. SIGKILL can therefore leave it waiting for a close
                    # sentinel that will never arrive (upstream timeout: 30min).
                    missing_since = None
                    loop = asyncio.get_running_loop()
                    while not pending.done():
                        await asyncio.wait({pending}, timeout=0.25)
                        if pending.done():
                            break
                        if native_writer_active():
                            missing_since = None
                        elif missing_since is None:
                            missing_since = loop.time()
                        elif loop.time() - missing_since >= 2.0:
                            raise RuntimeError("Native translation process exited without closing progress")
                    try:
                        event = pending.result()
                    except StopAsyncIteration:
                        break
                    # Drain even after finish; child may still fail.
                    yield event
                finally:
                    if not pending.done():
                        pending.cancel()
                        with suppress(asyncio.CancelledError):
                            await pending
    finally:
        if native_writer_active():
            raise RuntimeError("Native translation process has not stopped")


async def quota_interruptible_stream(stream, quota_event):
    """Stop a stalled native writer when the authenticated router sees quota429.

    The pinned OpenAI translator retries RateLimitError up to 100 times per
    segment. Await both the pending native progress and quota notification,
    then await generator shutdown before the agent archives or defers.
    """
    async with aclosing(stream) as events:
        if quota_event is None:
            async for item in events:
                yield item
            return
        waiter = asyncio.create_task(quota_event.wait())
        try:
            while True:
                if quota_event.is_set():
                    raise RuntimeError("Gemini Free quota wait required")
                pending = asyncio.create_task(anext(events))
                try:
                    await asyncio.wait({pending, waiter}, return_when=asyncio.FIRST_COMPLETED)
                    if quota_event.is_set():
                        raise RuntimeError("Gemini Free quota wait required")
                    try:
                        item = pending.result()
                    except StopAsyncIteration:
                        return
                finally:
                    if not pending.done():
                        pending.cancel()
                    # Never leave an __anext__ task writing after aclose; preserve
                    # unexpected native errors, including failure to stop.
                    with suppress(asyncio.CancelledError, StopAsyncIteration):
                        await pending
                yield item
        finally:
            waiter.cancel()
            with suppress(asyncio.CancelledError):
                await waiter
