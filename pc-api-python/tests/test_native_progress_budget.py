import asyncio
import contextlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class NativeProgressBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_progress_times_out_and_calls_abort_before_close(self):
        from native_translation_lifecycle import bounded_native_progress_stream, NativeProgressTimeout
        cleanup = asyncio.Event()
        aborted = []
        async def hung():
            try:
                yield {"type": "progress_update", "overall_progress": 32}
                await asyncio.Event().wait()
            finally:
                cleanup.set()
        async def abort():
            aborted.append(True)
        events = []
        with self.assertRaisesRegex(NativeProgressTimeout, "no progress"):
            async with contextlib.aclosing(bounded_native_progress_stream(
                hung(), idle_timeout_seconds=0.04, max_total_seconds=1.0, abort=abort
            )) as stream:
                async for item in stream:
                    events.append(item)
        self.assertEqual(len(events), 1)
        self.assertTrue(aborted)
        self.assertTrue(cleanup.is_set())

    async def test_total_deadline_applies_even_when_progress_events_continue(self):
        from native_translation_lifecycle import bounded_native_progress_stream, NativeProgressTimeout
        async def endless():
            while True:
                yield {"type": "progress_update", "overall_progress": 20}
                await asyncio.sleep(0.02)
        with self.assertRaisesRegex(NativeProgressTimeout, "overall"):
            async with contextlib.aclosing(bounded_native_progress_stream(
                endless(), idle_timeout_seconds=0.10, max_total_seconds=0.08
            )) as stream:
                async for _ in stream:
                    pass

    async def test_repeated_identical_progress_or_logs_do_not_refresh_idle_budget(self):
        from native_translation_lifecycle import bounded_native_progress_stream, NativeProgressTimeout
        aborts = []
        async def stagnant():
            yield {"type": "progress_update", "overall_progress": 52, "phase": "processing"}
            while True:
                await asyncio.sleep(0.01)
                yield {"type": "progress_update", "overall_progress": 52, "phase": "processing"}
                yield {"type": "log", "message": "retrying provider request"}
        async def abort():
            aborts.append(True)
        with self.assertRaisesRegex(NativeProgressTimeout, "no progress"):
            async with contextlib.aclosing(bounded_native_progress_stream(
                stagnant(), idle_timeout_seconds=0.065,
                max_total_seconds=0.30, abort=abort
            )) as stream:
                async for _ in stream:
                    pass
        self.assertEqual(aborts, [True])

    async def test_increasing_progress_refreshes_idle_budget_until_finish(self):
        from native_translation_lifecycle import bounded_native_progress_stream
        async def increasing():
            for value in (10, 20, 30, 50, 70):
                await asyncio.sleep(0.025)
                yield {"type": "progress_update", "overall_progress": value,
                       "phase": "processing"}
            yield {"type": "finish", "overall_progress": 100}
        async with contextlib.aclosing(bounded_native_progress_stream(
            increasing(), idle_timeout_seconds=0.06,
            max_total_seconds=0.25
        )) as stream:
            result = [event async for event in stream]
        self.assertEqual(result[-1]["type"], "finish")

    async def test_expired_budget_kills_exclusive_native_child(self):
        import multiprocessing
        import time
        from native_translation_lifecycle import (
            bounded_native_progress_stream, terminate_current_native_children,
            NativeProgressTimeout,
        )
        child = multiprocessing.get_context("fork").Process(target=time.sleep, args=(15,))
        child.start()
        async def hung():
            yield {"type": "progress_update", "overall_progress": 33}
            await asyncio.Event().wait()
        try:
            with self.assertRaises(NativeProgressTimeout):
                async with contextlib.aclosing(bounded_native_progress_stream(
                    hung(), idle_timeout_seconds=0.04, max_total_seconds=0.2,
                    abort=terminate_current_native_children,
                )) as stream:
                    async for _ in stream:
                        pass
            self.assertFalse(child.is_alive(), "timed-out provider must not orphan subprocess")
        finally:
            if child.is_alive():
                child.kill()
            child.join(3)

    async def test_healthy_stream_preserves_finish(self):
        from native_translation_lifecycle import bounded_native_progress_stream
        async def healthy():
            yield {"type": "progress_update", "overall_progress": 27}
            yield {"type": "finish", "overall_progress": 100}
        events = []
        async with contextlib.aclosing(bounded_native_progress_stream(
            healthy(), idle_timeout_seconds=0.08, max_total_seconds=0.2
        )) as stream:
            async for e in stream:
                events.append(e["type"])
        self.assertEqual(events, ["progress_update", "finish"])


if __name__ == "__main__":
    unittest.main()
