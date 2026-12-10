"""Bounded Retry-After handling for the protected PDFTR Gemini Free gateway."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import re
from urllib.parse import urlparse

GEMINI_GATEWAY_BASE = "https://pdftr.oligami.workers.dev/internal/gemini/v1"
MIN_WAIT_SECONDS = 60
DEFAULT_WAIT_SECONDS = 900
MAX_WAIT_SECONDS = 604800

# A trusted Gemini Gateway 503 with Retry-After represents a transient
# provider failure. A longer floor prevents nested retries from burning the
# weekly request budget while upstream is unavailable.
PROVIDER_503_MIN_WAIT_SECONDS = 900
PROVIDER_503_MAX_WAIT_SECONDS = 3600


def trusted_gemini_503_wait(status: int, header: str | None, base_url: str | None) -> int | None:
    if status != 503 or not is_gemini_gateway_route(base_url):
        return None
    if not isinstance(header, str) or not re.fullmatch(r"[1-9][0-9]{0,5}", header.strip()):
        return None
    delay = int(header.strip())
    return max(PROVIDER_503_MIN_WAIT_SECONDS, min(PROVIDER_503_MAX_WAIT_SECONDS, delay))



def is_gemini_gateway_route(base_url: str | None) -> bool:
    if not isinstance(base_url, str):
        return False
    parsed = urlparse(base_url.rstrip("/"))
    expected = urlparse(GEMINI_GATEWAY_BASE)
    return (
        parsed.scheme == expected.scheme
        and parsed.netloc == expected.netloc
        and parsed.path == expected.path
        and not parsed.params
        and not parsed.query
        and not parsed.fragment
    )


def quota_retry_after_seconds(header: str | None, *, now: datetime | None = None) -> int:
    """Accept seconds or HTTP-date; never hot-loop or sleep forever on an invalid hint."""
    delay = DEFAULT_WAIT_SECONDS
    if isinstance(header, str) and header.strip():
        raw = header.strip()
        try:
            delay = float(raw) if raw.isascii() else DEFAULT_WAIT_SECONDS
            if not delay.is_integer():
                delay = DEFAULT_WAIT_SECONDS
        except (ValueError, OverflowError, AttributeError):
            try:
                stamp = parsedate_to_datetime(raw)
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                when = now if now is not None else datetime.now(timezone.utc)
                delay = (stamp - when).total_seconds()
            except (TypeError, ValueError, OverflowError):
                delay = DEFAULT_WAIT_SECONDS
    if not isinstance(delay, (int, float)) or not (-float("inf") < delay < float("inf")):
        delay = DEFAULT_WAIT_SECONDS
    return int(max(MIN_WAIT_SECONDS, min(MAX_WAIT_SECONDS, delay)))


def quota_wait_for_state(state: dict | None, *, router_used: bool) -> int | None:
    """Only a vetted Gemini router quota response can defer a translation job."""
    if not router_used or not isinstance(state, dict):
        return None
    value = state.get("quota_defer_seconds")
    if type(value) is not int or not (MIN_WAIT_SECONDS <= value <= MAX_WAIT_SECONDS):
        return None
    return value


async def request_quota_deferral(client, worker_api: str, agent_token: str,
                                 job_id: str, retry_after_seconds: int, *,
                                 worker_id: str, claimed_at: str,
                                 reason: str = "quota_exhausted") -> dict:
    """Perform an authenticated, lease-bound D1 transition and verify acceptance."""
    if reason not in ("quota_exhausted", "provider_unavailable"):
        raise ValueError("Invalid defer reason")
    if not isinstance(job_id, str) or not job_id or not (MIN_WAIT_SECONDS <= retry_after_seconds <= MAX_WAIT_SECONDS):
        raise ValueError("Invalid Free quota defer request")
    if not isinstance(worker_id, str) or not worker_id or not isinstance(claimed_at, str) or not claimed_at:
        raise ValueError("Missing claimed-job identity")
    resp = await client.post(
        f"{worker_api.rstrip('/')}/agent/jobs/{job_id}/defer",
        json={"reason": reason, "retry_after_seconds": retry_after_seconds,
              "worker_id": worker_id, "claimed_at": claimed_at},
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    resp.raise_for_status()
    body = resp.json()
    if not isinstance(body, dict) or body.get("ok") is not True or body.get("status") != "queued":
        raise RuntimeError("Worker quota defer was not acknowledged")
    return body


def _has_gemini_gateway(state: dict) -> bool:
    providers = state.get("providers")
    return isinstance(providers, list) and any(
        isinstance(provider, dict) and is_gemini_gateway_route(provider.get("base_url"))
        for provider in providers
    )


def record_router_request_result(state: dict, request_body: bytes, *, succeeded: bool) -> None:
    """Record the final router outcome for a logical HTTP translation request.

    Historical upstream HTTP failures remain in provider statistics for
    diagnostics; they must not imply that this translation unit is missing.
    Fingerprints prevent source text or prompts from entering state/logs.
    A successful identical retry wins over a concurrent failed attempt.
    """
    if not isinstance(state, dict) or not isinstance(request_body, bytes) or not _has_gemini_gateway(state):
        return
    outcomes = state.setdefault("router_request_outcomes", {})
    if not isinstance(outcomes, dict):
        return
    key = hashlib.sha256(request_body).hexdigest()
    if succeeded:
        outcomes[key] = True
    else:
        outcomes.setdefault(key, False)


def gemini_failed_segment_count(state: dict | None, *, router_used: bool) -> int:
    """Count unresolved router requests, not historical upstream failures.

    pdf2zh-next can emit `finish` despite permanently failed requests, so
    only requests with no successful equivalent response block completion.
    """
    if not router_used or not isinstance(state, dict) or not _has_gemini_gateway(state):
        return 0
    outcomes = state.get("router_request_outcomes")
    if isinstance(outcomes, dict) and outcomes:
        return sum(outcome is False for outcome in outcomes.values())
    # Legacy/synthetic router states can contain counted provider failures
    # without a per-logical-request outcome ledger. Treat those failures as
    # unresolved rather than publishing a potentially untranslated PDF.
    # A populated outcome ledger takes precedence: later successful retries
    # legitimately resolve earlier HTTP errors.
    stats = state.get("stats")
    if not isinstance(stats, dict):
        return 0
    unresolved = 0
    for provider in state["providers"]:
        if not isinstance(provider, dict) or not is_gemini_gateway_route(provider.get("base_url")):
            continue
        provider_stats = stats.get(provider.get("id"))
        if not isinstance(provider_stats, dict):
            continue
        failed = provider_stats.get("failure_count")
        if type(failed) is int and failed > 0:
            unresolved += failed
    return unresolved


def router_cache_model(job_id: str) -> str:
    """Isolate cached PDF translation paragraphs by stable opaque job identity.

    pdf2zh-next uses its OpenAI-compatible model setting in the SQLite cache
    key. The local router replaces the request's model with the real provider
    model before sending upstream, so this identifier is never the provider
    selection. This prevents text cached for one user/job from being reused
    as the result for another user's document.
    """
    import hashlib

    if not isinstance(job_id, str) or not job_id:
        raise ValueError("Invalid job ID for translation cache")
    return "route-" + hashlib.sha256(job_id.encode("utf-8")).hexdigest()[:14]
