# PDFTR PC Recovery Main-Branch Backport

> Source integrity review for prior approved PDFTR 99%-stuck and Gemini 503 recovery.

**Goal:** Preserve the existing deployed safe PDFTR recovery and provider-unavailable behavior in GitHub main without inadvertently importing unfinished Drive OAuth and other unrelated stage work.

**Base:** main `32a6c893a2ac7e935c5573eedd0b5a899a3942f1`, rebased to the most recent main after the Worker-only PR #33 merge.

## Scope
- `pc-api-python/main.py`: one-attempt/one-progress-epoch reporting, bounded same-Gemini cached missing-segment retry, optional native-free fallback disabled by default only when a router provider is present; bounded watchdog in native-only mode; 503 typed provider defer; preserve `finish` + successful outputs guard.
- `pc-api-python/recovery_policy.py` and `native_translation_lifecycle.py`: retry and child teardown policies.
- `pc-api-python/router.py` and `quota_defer.py`: protected single Gemini endpoint and exact Retry-After 503 handling, 429 remains quota, logical request outcomes and backward-compatible fail-closed historical request statistics, no raw upstream body forwarding.
- `frontend/src/pages/JobDetail.tsx`, `frontend/src/progressAttempt.ts`: show a bounded attempt number and provider identity; preserve other UI paths.
- Python tests (preexisting updated + new) and frontend unit tests; integrate new frontend tests into standard npm test.

## Explicit exclusions
- No Drive or OAuth source, no Firebase stage or Cloudflare secrets, no new GCP project, no user historical job retries, no provider/model swap, no production PC/Pages rollout from this source-only PR.
- No change to old locally dirty checkout. Existing live PC image uses an audited overlay and remains separate; this source-only PR does not assert byte-for-byte identity with the overlay.
- The main-origin source intentionally retains its existing provider-selection policy instead of silently importing independent source branch's Ollama policy; this needs separate policy review, not this recovery PR.
- Do not claim actual Japanese Gemini translated/bilingual PDF success; latest live smoke 48557028326 returned Google HTTP503, safely deferred and synthetic job deleted.

## RED/GREEN verification
- Recovery policy tests RED4 -> GREEN4, native stream watchdog RED6 -> GREEN6.
- Gemini trusted 503 deferral and raw stats fallback tests RED then GREEN22; 4 agent E2E tests, old legacy failure-statistic case failed after backport and was corrected with a conservative fail-closed fallback when no valid request ledger exists. The previous one-pass regression test was updated to verify exactly two bounded attempts, terminal failed and never `succeeded`.
- `npm test` final exit0, including Python 68 tests, Worker tests/typechecks and frontend (including new attempt helper tests). `npm run build` success, `npm run check:prod-bundle` success, `python3 -m compileall -q pc-api-python` success, `git diff --check` success.

## Release gate
1. Commit scoped files in isolated worktree and rebase onto actual remote main after PR #33.
2. Push PR, verify GitHub Python3.11 + full Playwright/secret scanning CI, repair genuine CI regressions before merge.
3. Merge normally only after green and clean, verify main Git SHA and postmerge CI.
4. Leave running production images and Gateway 0% DSH candidate untouched. Human-visible completion still pending genuine provider success.
