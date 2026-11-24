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
4. PC router recognizes **exact protected Gemini base URL** and a 429 response; it preserves sanitized bounded Retry-After, prevents fallback to other providers on that quota response, tracks provider 429 and sets a job-local signal. The quota marker is sticky for the entire job attempt, even when other in-flight segments subsequently succeed. New segment calls after the first Gemini429 are rejected locally without sending upstream. Header supports integer seconds or HTTP-date, defaults to 900 seconds, clamps 60..604800 seconds.
5. PC agent on confirmed quota failure, including a library stream that exits without raising but still has the quota marker, sends authenticated lease-bound defer to Worker. It skips terminal failed and other-provider retries **only if Worker confirms durable deferral**. On Worker deferral rejection, agent falls back to existing failure path rather than claiming the job was saved.

## Tests and proof

- `node --test worker/tests/jobDeferralRoute.test.cjs`: 3/3 integration tests using SQLite-backed D1 adapter with real Worker bundle. Covers unauthorized agent, bad delay/reason, forged/stale lease, queued deadline suppression, due-time auto-claim, finished job refusal, expired public job, additive migration on old schema, latest schema indexes.
- `python3 -m unittest discover -s pc-api-python/tests -p 'test_*.py'`: 11/11, including actual `agent_loop` mocked-producer path, quota to no-fallback defer and helper HTTP request assertions, bounded Retry-After, invalid response safety.
- Full `npm --prefix worker test`: **31/31 passing** (typecheck and 6+9+5+8+3 tests), `npm --prefix worker run build`: **dry-run succeeded**; Python `compileall` and `python3 -m unittest discover -s pc-api-python/tests`: **11/11 passing**, `git diff --check`: clean. Results in temporary terminal logs and captured test run output. Revalidate after final doc commit.
- Both new Worker and Python regression paths were initially observed RED for the intended missing behavior, then GREEN after implementation; additional schema-index regression observed RED before index addition.
- No secrets, user PDFs, payment setup, project keys, automations, remote D1 migration or Cloudflare deploy changed.

## Unverified limitations / next acceptance

**D1 reclaim is not proof of exact page-level recovery after container replacement.** D1 preserves job status, deadline, retry count, last progress and input reference; an agent reclaim restarts the translation attempt. A separately installed isolated Python3.12 `pdf2zh-next==2.10.2` environment was later used for genuine 2p/10p BabelDOC processing against only a local mock API. Distinct processes with the same HOME persisted SQLite translation cache and reissued only two mock probe requests for repeated documents; after synthetic HTTP400 failures, re-executing with the same cache repaired an incomplete PDF. **This does not verify cache persistence after Docker/container recreation**, because Compose mounts only `/data`, not `~/.cache/pdf2zh_next`. A single persistent plaintext cache without per-job deletion and privacy protection is not approved. See `docs/experiments/pdftr-synthetic-10page-e2e-20261124.md`.

Before release: confirm translation engine checkpoint/cache under restarts, representative multi-page synthetic PDF E2E with actual 3.1 provider, sustained 429/503 behavior, Free RPM/TPM/RPD, legitimate available projects, exact shared weekly budget, no-billing controls and privacy notice. Then apply D1 migration 0018 **before** rolling out Worker and PC agent code, independently verify migration, and run a canary/rollback. No production changes authorized by this stage.

## Rollback

Implementation commits: Worker and D1 foundation `090aa3b`, Python quota handling `a1c5eaf`, on branch `pdftr/gemini-gateway-20261123`. All changes are additive/staged local source. Deployment not performed; reverting Git commit reverts code. After a future additive D1 migration, reverting code would leave harmless unused columns; avoid destructive down-migrations in production.


## 2026-11-24 JST 19:xx — measured PDF continuation / safety fixes (STAGED)

User verbatim: 「Continue」. Assistant implementation findings (not additional user decisions):

- Synthetic-only 2-page genuine pdf2zh-next pipeline: 47 mock calls first pass, 2 on subsequent Python process (35 SQLite cache rows); 10-page: 137 calls first, 2 on rerun (92 rows; 124 within-first-run cache hits). Mono+dual PDFs parsed with correct page counts and extracted Japanese markers. This is a **local mock API**, not a Google 3.1 live E2E or representative real paper quota.
- Injected many HTTP400 responses after first 18 successes in 2-page run: engine still produced `finish` and PDF with only 9 occurrences of a known marker vs 29 after a clean/recovered run. Reruns took 49, then 32, then 2 mock HTTP requests; incomplete output is a real failure mode even with structural PDF success.
- Python agent now refuses to mark Gemini attempts successful when any protected Gateway segment failed, when `finish` is absent, or when quota429 is pending; known invalid `finish` does not set job progress to 100%. Legacy outer fallback for other provider failures is not yet removed while real Gemini reliability remains unverified.
- PC router preserves Gemini429 as a sticky job state and short-circuits new post-429 segment requests. Translation cache model is now a stable SHA256-derived **job-scoped key** (under 20 characters), while the router still forwards the real provider model, protecting against cross-job cache reuse.
- Worker defer SQL now returns 409 instead of accepting a public guest job whose proposed retry time exceeds `public_expires_at` (normally created+24h). This prevents false indefinite waits but **does not solve week-long guest resumption within the current retention policy**.
- New synthetic-only fixtures and mock harness: `scripts/generate_pdftr_synthetic_paper.py`, `scripts/test_pdftr_synthetic_e2e.py`, tests in `scripts/tests/`. Harness refuses non-synthetic PDFs by title/author before logging; no user PDF, Google key, production endpoint or billing consumed.
- Production D1 migration 0018 still pending. Do not automatically deploy or extend retention. Real 3.1 API multi-page acceptance, Free per-project quota, output fidelity, secure cache lifecycle, weekly numeric limit, public privacy notice and controlled cutover remain OPEN.
