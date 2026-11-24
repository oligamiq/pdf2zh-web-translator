"""Bounded Retry-After handling for the protected PDFTR Gemini Free gateway."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

GEMINI_GATEWAY_BASE = "https://pdftr.oligami.workers.dev/internal/gemini/v1"
MIN_WAIT_SECONDS = 60
DEFAULT_WAIT_SECONDS = 900
MAX_WAIT_SECONDS = 604800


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
                                 worker_id: str, claimed_at: str) -> dict:
    """Perform an authenticated, lease-bound D1 transition and verify acceptance."""
    if not isinstance(job_id, str) or not job_id or not (MIN_WAIT_SECONDS <= retry_after_seconds <= MAX_WAIT_SECONDS):
        raise ValueError("Invalid Free quota defer request")
    if not isinstance(worker_id, str) or not worker_id or not isinstance(claimed_at, str) or not claimed_at:
        raise ValueError("Missing claimed-job identity")
    resp = await client.post(
        f"{worker_api.rstrip('/')}/agent/jobs/{job_id}/defer",
        json={"reason": "quota_exhausted", "retry_after_seconds": retry_after_seconds,
              "worker_id": worker_id, "claimed_at": claimed_at},
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    resp.raise_for_status()
    body = resp.json()
    if not isinstance(body, dict) or body.get("ok") is not True or body.get("status") != "queued":
        raise RuntimeError("Worker quota defer was not acknowledged")
    return body
