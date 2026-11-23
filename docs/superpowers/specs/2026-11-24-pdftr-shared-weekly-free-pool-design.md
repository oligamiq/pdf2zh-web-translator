# PDFTR shared weekly Free request pool — 2026-11-24

## Decision and boundaries
User-approved: PDFTR, not the Gemini gateway, owns one weekly budget shared across all PDFTR Free users. Do not create per-user weekly allocations. Retain existing per-user daily job limits and separate BYOK routes. No Gemini gateway changes, no Paid plan, and no production rollout in this implementation.

## Approaches
- Router-owned budget: rejected; would couple a general multi-client gateway to PDFTR users.
- PC-process-local counter: rejected; concurrent agents/restarts cannot guarantee a global cap.
- **Chosen: PDFTR Worker D1 atomic counter at the authenticated Gemini relay**, where each shared-Free call passes before forwarding to the Gemini gateway. D1 is already attached and per-period UPSERT conditional write can reject the excess atomically.

## Behavior
- Count one admission credit per authenticated, valid Gemini relay request **attempt**, before external call; no refund for upstream 429/5xx or disconnect, as the request still consumes the shared attempt budget. Invalid/missing bearer, method and media type do not consume.
- Shared accounting, not based on IP/Firebase identity. Monday 00:00 JST starts a new period; period identity is a stable UTC timestamp. No cron or cleanup required. Old rows can be aged later by maintenance.
- Configurable positive integer `PDFTR_FREE_WEEKLY_REQUEST_LIMIT`, required to activate the Gemini relay; fail closed on missing/invalid config, missing migration, D1 failure, or exhaustion. Existing live Ollama route is not modified.
- Existing `/limits` should include read-only `free_shared_weekly_requests` state if configured, without changing current fields or leaking credentials. No weekly capacity reservation against Google; Google RPM/TPM/RPD and 429 remain authoritative.
- D1 migration is deployment prerequisite. No default amount chosen; the operator supplies the cap after observing actual Google Free project capacity.

## Known limits
This meter caps ingress attempts on the specifically authenticated PDFTR->Gemini relay path. It does not implement a broader gateway-wide Google accounting ledger, token weighting, Free fairness/per-job ceiling, or a weekly promise of successful PDF translations. The gateway's own upstream safety limits stay intact. Before production activate, validate real synthetic PDF E2E, privacy disclosure, and configured numerical budget.
