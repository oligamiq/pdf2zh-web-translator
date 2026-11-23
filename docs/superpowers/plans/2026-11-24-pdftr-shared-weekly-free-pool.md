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

## Execution evidence (2026-11-24, oligami-xubuntu)
- Previous baseline: `cd worker && npm test` exit 0 before changes.
- RED: `npm run test:weekly-free` failed when the module did not exist; relay cap cases initially failed 3 assertions; /limits shared-pool shape initially failed 1 assertion.
- GREEN: `npm run test:weekly-free` 5/5; `npm run test:gemini-relay` 8/8; full `cd worker && npm test` exit 0 with retention 6/6, publicFallback 8/8, weeklyFree 5/5, geminiRelay 8/8 (27/27 tests).
- Real concurrent SQLite check, using migration 0017 and conditional single-statement UPSERT with 72 parallel threads and cap 7: admitted 7, rejected 65, stored count 7. No oversubscription.
- `cd worker && npm run build` Wrangler 4.105.0 dry-run exit 0, upload 205.32KiB / gzip 43.98KiB; no cloud deploy performed.
- `git diff --cached --check` passed before commit. Feature commit `033b4d82e4d29d087239c439c3cd2e8f7d339e96`.
- Source branch `pdftr/gemini-gateway-20261123`, no uncommitted files at commit verification.
- NOT DONE: production migration, numeric weekly cap/secret setup, PDFTR production deployment, real synthetic PDF E2E and privacy/cost release gates. Gateway unchanged. No Google weekly capacity is reserved.
- Review: author self-reviewed the atomic SQL, week boundary, auth path, fail-closed behavior and limits response. Independent subagent review not conducted.

## 2026-11-24 continuation: production D1 + frontend release-gate evidence

- Remote Cloudflare PDFTR D1 `pdf2zh-db` migration list BEFORE change contained only `0017_free_weekly_gateway_requests.sql`. Query of `sqlite_master` showed that the table did not yet exist.
- Applied `0017` to existing **remote production D1** with Wrangler migrations apply (exit 0); Wrangler migration tooling reports automatic backup. Subsequent read-only `sqlite_master` query showed `free_gateway_weekly_requests` with expected schema and `wrangler d1 migrations list --remote` reported **No migrations to apply**. No PDFTR Worker deployment; prod traffic remains prior baseline.
- Current remote PDFTR Worker secret names were read-only verified: gateway-only `GEMINI_GATEWAY_BEARER` and `PDFTR_GEMINI_PROXY_TOKEN` are **absent**, as was expected. Never print or commit secret values; local bridge file exists, mode 0600.
- Fresh `npm --workspace frontend run build`: exit 0; `npm --workspace frontend run check:prod-bundle`: exit 0; `npm --workspace frontend run typecheck`: exit 0. Earlier Vinxi failure is no longer reproducible in the present environment; this does not prove its original cause.
- Initial Playwright E2E 47/49 tests failed because Playwright's bundled headless-shell binary was missing. Using existing system Google Chrome 157 by a **disabled-by-default opt-in** environment flag `PDFTR_E2E_SYSTEM_CHROME=1` allowed browser launch, but Playwright's recording option also needed a missing ffmpeg binary. The opt-in flag now disables video recording only for system Chrome; normal CI mode is unchanged.
- Confirmed failing single-target test (missing ffmpeg), then successful same test with opt-in no-video; fresh full `PDFTR_E2E_SYSTEM_CHROME=1 npm --workspace frontend run test:e2e -- --workers=2 --retries=0 --reporter=line` exited 0 with **49/49 passing**. Full run included isolated `vinxi build:e2e` and local Wrangler Pages preview; no production deployment.
- Fresh `npm run test:python` exit0 (3 unit tests + 3 error-extraction checks). A Worker typecheck process segfaulted while a browser E2E process was running; root cause unproven. Fresh **isolated** `npm --workspace pdf2zh-worker test` exited0 (27/27). Do not infer earlier segfault was a code/test failure or that it has been permanently fixed.
- Still blocked: definitive real Google Free active rate limits for this specific project/model (only owner AI Studio shows current RPM/TPM/RPD, so no weekly numeric cap chosen); no PDFTR production gateway secrets set; no **real complete PDF** translation through Gemini verified; no Free-tier privacy/disclosure approval. Do not route public user PDFs to Google's unpaid model without explicit consent/terms.
- IMPORTANT: The existing legacy `scripts/e2e-real-conversion-smoke.sh` creates a new Docker Compose project and uses the environment secrets; it was inspected but **not run**. No Docker/Nix setup or new host containers were created under this continuation.
- Release status: D1 schema prepared, frontend build and UI E2E verified, Worker tests verified; **production Ollama-to-Gemini cutover still not performed**. Next: decide capacity and privacy; stage protected secrets without accidental Worker deployment; validate real synthetic PDF output and rollback; controlled deploy.
