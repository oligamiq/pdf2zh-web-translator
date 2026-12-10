"""Bounded PDF translation recovery and attempt-scoped progress policy.

Keep fallback decisions independent of incidental provider HTTP failure counters.
"""
import time

MAX_GEMINI_RECOVERY_PASSES = 1


def choose_engine_types(providers, *, enable_native_fallback=False):
    """Preserve provider order, but do not silently fall back to unreliable native free."""
    has_router = any(
        isinstance(provider, dict) and provider.get("provider_type") != "siliconflow_free"
        for provider in providers
    )
    engine_types = []
    for provider in providers:
        if not isinstance(provider, dict):
            continue
        if provider.get("provider_type") == "siliconflow_free":
            if has_router and not enable_native_fallback:
                continue
            engine_types.append("SiliconFlowFree")
        elif "OpenAICompatible" not in engine_types:
            engine_types.append("OpenAICompatible")
    return engine_types


def should_recover_router_attempt(*, unresolved_count, recovery_pass):
    return (
        isinstance(unresolved_count, int) and unresolved_count > 0
        and isinstance(recovery_pass, int)
        and 0 <= recovery_pass < MAX_GEMINI_RECOVERY_PASSES
    )


def next_attempt_epoch(previous_epoch, *, now_ms=None):
    """Strictly advance the attempt clock even across same-millisecond attempts."""
    if now_ms is None:
        now_ms = time.time_ns() // 1_000_000
    return max(int(previous_epoch) + 1, int(now_ms))
