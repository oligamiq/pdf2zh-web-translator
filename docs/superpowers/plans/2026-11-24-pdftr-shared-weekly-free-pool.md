# Implementation plan — PDFTR shared weekly Free request pool

Spec: docs/superpowers/specs/2026-11-24-pdftr-shared-weekly-free-pool-design.md
Repo: /home/oligami/projects/pdf2zh-web-translator, existing isolated feature branch pdftr/gemini-gateway-20261123
Do not deploy Cloudflare, set real secrets or update main. Baseline worker `npm test` passed before changes.

## Task 1: Weekly quota storage and core TDD
Files: worker/src/weeklyFreeBudget.ts, worker/tests/weeklyFreeBudget.test.cjs, worker/migrations/0017_free_weekly_gateway_requests.sql, worker/schema.sql.
- RED: JST Monday boundary, invalid budget, remaining, atomic one-credit reservation, exhausted-budget/no-overrun, and schema-error fail-closed tests.
- GREEN: SQL INSERT..ON CONFLICT conditional + meta.changes, read-only SELECT, stable UTC-period string computed from JST week.
- Verify unit tests, TS types and local SQLite ON CONFLICT guard.

## Task 2: Relay gating and request handling
Files: worker/src/geminiRelay.ts, worker/tests/geminiRelay.test.cjs, worker/tests/geminiRelayRoute.test.cjs, worker/package.json.
- RED: invalid or missing weekly config returns 503 before upstream; exhausted pool returns 429; invalid auth/no media/method don't charge; 429 upstream still charges; SSE passes through without buffering.
- GREEN: reserve after auth/method/type checks, just before upstream fetch; no change to upstream bearer, headers or streaming.
- Verify tests, types, integration harness.

## Task 3: Client-visible pool status and release documentation
Files: worker/src/index.ts, worker/tests/weeklyFreeBudget.test.cjs, worker/README.md.
- RED: read-only remaining and reset timing, total across Free callers, no independent per-account week; malformed budget fail closed.
- GREEN: expose shared state on GET /limits without breaking daily fields (only when valid config); document migrations/config/rollback.
- Run complete worker npm test and Wrangler dry-run without deployment; check git diff --check, no secrets, commit and checkpoint.
