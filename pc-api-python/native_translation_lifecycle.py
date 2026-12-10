"""Lifecycle adapter for the pinned pdf2zh-next 2.10.2 subprocess engine.

The public generator can break at 'finish' without awaiting its inner
generator's finalizer. Consume the subprocess stream directly and await
closure before declaring the writer finished. Never enable debug mode,
which runs BabelDOC in the PC API process instead of a child.
"""
import asyncio
from contextlib import aclosing, suppress
import multiprocessing
import math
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


class NativeProgressTimeout(RuntimeError):
    """A native translator failed to report progress before its deadline."""


async def terminate_current_native_children():
    """Stop the native writer(s) of the single active job before closing its stream.

    The agent refuses a new job when any multiprocessing child is active; therefore
    children present at this point belong to the current exclusive translation job.
    """
    children = list(multiprocessing.active_children())
    for child in children:
        if child.is_alive():
            child.terminate()
    for child in children:
        if child.is_alive():
            await asyncio.to_thread(child.join, 2.0)
        if child.is_alive():
            child.kill()
            await asyncio.to_thread(child.join, 2.0)
    if any(child.is_alive() for child in children):
        raise RuntimeError("Native translator subprocess still alive after deadline")


async def bounded_native_progress_stream(
    stream, *, idle_timeout_seconds=240.0, max_total_seconds=1200.0, abort=None
):
    """Bound a native free engine's silent retries and entire translation attempt.

    The upstream native engine can retry 429/5xx internally many times, without
    forwarding progress. Stop the exclusive child before canceling anext, so
    closing the upstream generator cannot strand a live translation writer.
    """
    if idle_timeout_seconds <= 0 or max_total_seconds <= 0:
        raise ValueError("Translation watchdog limits must be positive")
    loop = asyncio.get_running_loop()
    started_at = loop.time()
    last_progress_at = started_at
    highest_progress = float("-inf")
    active_phase = None
    async with aclosing(stream) as events:
        while True:
            now = loop.time()
            total_remaining = max_total_seconds - (now - started_at)
            idle_remaining = idle_timeout_seconds - (now - last_progress_at)
            if total_remaining <= 0 or idle_remaining <= 0:
                if abort is not None:
                    await abort()
                if idle_remaining <= total_remaining:
                    raise NativeProgressTimeout(
                        f"Native provider stalled: no progress for {idle_timeout_seconds:g}s; translation child stopped"
                    )
                raise NativeProgressTimeout(
                    f"Native provider exceeded overall translation time limit ({max_total_seconds:g}s)"
                )
            idle_first = idle_remaining <= total_remaining
            timeout = min(idle_remaining, total_remaining)
            cause = "overall translation time limit"
            pending = asyncio.create_task(anext(events))
            try:
                done, _ = await asyncio.wait({pending}, timeout=timeout)
                if not done:
                    if abort is not None:
                        await abort()
                    pending.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await asyncio.wait_for(pending, timeout=3.0)
                    if idle_first:
                        cause = f"no progress for {idle_timeout_seconds:g}s"
                    raise NativeProgressTimeout(
                        f"Native provider stalled: {cause}; translation child stopped"
                    )
                try:
                    item = pending.result()
                except StopAsyncIteration:
                    return
                # Keep the idle clock tied to *actual advancement*, not the
                # arrival rate of identical progress events or retry logs.
                if isinstance(item, dict) and item.get("type") in ("progress_update", "finish"):
                    current = item.get("overall_progress")
                    advanced = (isinstance(current, (int, float))
                                and not isinstance(current, bool)
                                and math.isfinite(current)
                                and current > highest_progress)
                    phase = item.get("phase")
                    phase_changed = (isinstance(phase, str) and bool(phase)
                                     and phase != active_phase)
                    if advanced or phase_changed:
                        last_progress_at = loop.time()
                    if advanced:
                        highest_progress = current
                    if phase_changed:
                        active_phase = phase
            finally:
                if not pending.done():
                    pending.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await asyncio.wait_for(pending, timeout=3.0)
            yield item
