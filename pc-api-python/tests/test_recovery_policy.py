import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RecoveryPolicyTests(unittest.TestCase):
    def test_default_avoids_native_free_fallback_when_gemini_is_primary(self):
        from recovery_policy import choose_engine_types
        providers = [
            {"provider_type": "openai_compatible", "id": "gemini"},
            {"provider_type": "siliconflow_free", "id": "free"},
        ]
        self.assertEqual(choose_engine_types(providers), ["OpenAICompatible"])
        self.assertEqual(
            choose_engine_types(providers, enable_native_fallback=True),
            ["OpenAICompatible", "SiliconFlowFree"],
        )

    def test_native_only_job_still_runs(self):
        from recovery_policy import choose_engine_types
        self.assertEqual(
            choose_engine_types([{"provider_type": "siliconflow_free"}]),
            ["SiliconFlowFree"],
        )

    def test_only_unresolved_gemini_requests_get_one_cached_recovery_pass(self):
        from recovery_policy import should_recover_router_attempt
        self.assertTrue(should_recover_router_attempt(unresolved_count=1, recovery_pass=0))
        self.assertFalse(should_recover_router_attempt(unresolved_count=0, recovery_pass=0))
        self.assertFalse(should_recover_router_attempt(unresolved_count=1, recovery_pass=1))

    def test_attempt_epoch_is_increasing_even_if_clock_does_not(self):
        from recovery_policy import next_attempt_epoch
        self.assertEqual(next_attempt_epoch(1001, now_ms=1001), 1002)
        self.assertEqual(next_attempt_epoch(1001, now_ms=1003), 1003)


if __name__ == "__main__":
    unittest.main()
