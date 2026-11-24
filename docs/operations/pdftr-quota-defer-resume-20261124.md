# PDFTR Gemini 3.1 Flash-Lite — quota wait and automatic agent reclaim

Date: 2026-11-24 JST.

## Decision authority

**User verbatim**: 「1 推奨でいい / 2 後でやる / 3 その時になったら頼む / てことで開発を継続して」.

**Clarified referents (assistant interpretation)**:
- On Free API quota exhaustion, prefer preserving the job's persisted state and scheduling automatic resume after capacity resets.
- Defer adding up to ten independent Google Cloud projects; no credential creation or account onboarding today.
- Present a final reviewed production release package, including numeric Free weekly cap and data-use policy, when test evidence is ready; no immediate production deploy/approval.
- Keep `gemini-3.1-flash-lite` as the selected model, with no paid route. Remove other-provider automatic fallback for this path if full PDF reliability supports the user's previously stated no-fallback condition; do not preemptively claim that proof exists.

## Root cause / before

- Public Gemini relay returns 429 and Retry-After for exceeded D1 shared Free weekly budget or upstream Gateway rate limits.
- PC router previously handled ALL non-2xx responses as a reason to try another provider, discarded Retry-After and could route to SiliconFlow.
- Python agent treats exhausted translation as terminal failure, and Worker only claims immediately queued jobs with no persisted future-due time.
- This contradicts the desired pause/retry policy and can lose job lifecycle continuity. It may consume other provider quotas.

## Staged changes (not deployed)

1. Migration `worker/migrations/0018_quota_deferred_jobs.sql` adds `jobs.deferred_until`, `jobs.defer_count` and an indexed status/deferred deadline. `worker/schema.sql` updated for fresh databases.
2. Worker `/agent/jobs/:id/defer` is protected by the existing agent bearer, validates reason `quota_exhausted`, delay 1..604800 seconds and **exact worker_id and claimed_at lease identity**; max 24 deferrals. It atomically updates only the matching running, unexpired, undeleted job to queued with `waiting_quota` progress phase. It retains the job ID, input, provider snapshots and last reported progress metadata.
3. Worker claim endpoint filters `deferred_until` in its SELECT and in its atomic UPDATE, and resets it only when legitimately due. The claimed job payload now includes `claimed_at` for stale-agent protection. Expired public jobs still terminate.
4. PC router recognizes **exact protected Gemini base URL** and a 429 response; it preserves sanitized bounded Retry-After, prevents fallback to other providers on that quota response, tracks provider 429 and sets a job-local signal. A later successful request clears the marker. Header supports integer seconds or HTTP-date, defaults to 900 seconds, clamps 60..604800 seconds.
5. PC agent on confirmed quota failure, including a library stream that exits without raising but still has the quota marker, sends authenticated lease-bound defer to Worker. It skips terminal failed and other-provider retries **only if Worker confirms durable deferral**. On Worker deferral rejection, agent falls back to existing failure path rather than claiming the job was saved.

## Tests and proof

- `node --test worker/tests/jobDeferralRoute.test.cjs`: 3/3 integration tests using SQLite-backed D1 adapter with real Worker bundle. Covers unauthorized agent, bad delay/reason, forged/stale lease, queued deadline suppression, due-time auto-claim, finished job refusal, expired public job, additive migration on old schema, latest schema indexes.
- `python3 -m unittest discover -s pc-api-python/tests -p 'test_*.py'`: 11/11, including actual `agent_loop` mocked-producer path, quota to no-fallback defer and helper HTTP request assertions, bounded Retry-After, invalid response safety.
- Full `npm --prefix worker test`: **31/31 passing** (typecheck and 6+9+5+8+3 tests), `npm --prefix worker run build`: **dry-run succeeded**; Python `compileall` and `python3 -m unittest discover -s pc-api-python/tests`: **11/11 passing**, `git diff --check`: clean. Results in temporary terminal logs and captured test run output. Revalidate after final doc commit.
- Both new Worker and Python regression paths were initially observed RED for the intended missing behavior, then GREEN after implementation; additional schema-index regression observed RED before index addition.
- No secrets, user PDFs, payment setup, project keys, automations, remote D1 migration or Cloudflare deploy changed.

## Unverified limitations / next acceptance

**Not proof of actual translated-page checkpoint reuse.** D1 preserves the job's status, deadline, retry count, last progress and input reference; an agent reclaim restarts the translation attempt. Whether `pdf2zh_next` preserves already translated paragraphs after process exit is unverified because the package is absent in development host Python environments, and no full PDF translation test was run. Do not claim page-level resume without a fresh real test. Be careful interpreting `progress_percent` retained from the previous attempt.

Before release: confirm translation engine checkpoint/cache under restarts, representative multi-page synthetic PDF E2E with actual 3.1 provider, sustained 429/503 behavior, Free RPM/TPM/RPD, legitimate available projects, exact shared weekly budget, no-billing controls and privacy notice. Then apply D1 migration 0018 **before** rolling out Worker and PC agent code, independently verify migration, and run a canary/rollback. No production changes authorized by this stage.

## Rollback

Implementation commits: Worker and D1 foundation `090aa3b`, Python quota handling `a1c5eaf`, on branch `pdftr/gemini-gateway-20261123`. All changes are additive/staged local source. Deployment not performed; reverting Git commit reverts code. After a future additive D1 migration, reverting code would leave harmless unused columns; avoid destructive down-migrations in production.
