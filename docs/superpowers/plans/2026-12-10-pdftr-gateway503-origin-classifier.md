# PDFTR Safe Gateway HTTP 503 Origin Diagnostics

**Goal:** Distinguish upstream Google HTTP 503 from local Gateway coordinator/capacity HTTP 503 in PDFTR without modifying DSH traffic split, Gateway secrets, or routing.

**Observed defect:** Gateway already returns fixed `error.code` labels for its own 503 vs actual upstream 503. PDFTR's PC Router logs only HTTP 503, losing the code. Old Gateway source and Docker live router were read; root cause is missing pass-through of this sanitized distinction, not an assumption that Google is certainly at fault.

**Scope:** Add one bounded pure parser in `pc-api-python/router.py`, and call it only on HTTP503 from exact `is_gemini_gateway_route(base_url)`. Keep the value in job-scoped state and log only allowlisted constant code; no request text, response messages, credentials or provider project IDs. Streaming 503 without available body remains `UNKNOWN`. No D1 schema, provider selection, or quota/defer behavior change.

**Candidates:** (A) Deploy new Gateway version preview: rejected because the existing Gateway sets `workers_dev=false, preview_urls=false`, and the DSH 0% candidate cannot be displaced. (B) Use existing Gateway status response in PC Router: selected, no Gateway changes. (C) Google account console/private key checks: rejected because authenticated publisher account and provider key identity are not established.

**Steps:**
1. In isolated main-derived Git worktree, add focused failing tests for upstream_error vs capacity_busy, unknown/oversized/non-JSON bodies, non-Gateway 503, and no raw error text in logs.
2. Implement minimal parser and Router 503 instrumentation; run red/green targeted tests, Python suite, full npm test, static syntax and diff check.
3. Commit/push PR and verify GitHub CI before merge.
4. Build production candidate *FROM currently running exact production image* with only updated /app/router.py; preserve DSH Gateway 100%/0% and old PC image.
5. Precheck D1 zero active jobs, preserve complete Compose layers, recreate both PC and its namespace-sharing port-forward sidecar, require public JSON health ok=true/status=ok. Verify new log from one controlled synthetic PDF smoke, then cleanup D1, inspect metered count. No repeat probes unless new evidence.
6. Save Drive ACTIVE/checkpoint, permanent project evidence and raw user+final text verbatim. If Google upstream 503 remains, do not claim successful Japanese translated+bilingual PDF.
