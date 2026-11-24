# PDFTR quota-defer resume implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Let PDFTR Free Gemini translation jobs wait through provider quota resets and be reclaimed safely by the existing PC agent.

**Architecture:** D1 stores deferred_until/retry count; authenticated agent defer endpoint requeues a running job for its retry-after window; polling claims only due jobs. PC router detects quota refusal and PC agent triggers defer rather than fatal terminal failure. Preserve existing job ID and metadata; page cache reuse remains a separate acceptance step.

**Tech Stack:** Cloudflare Worker/Hono TypeScript, D1 SQLite, Python FastAPI/httpx, node:test, unittest.

**Spec:** docs/superpowers/specs/2026-11-24-quota-defer-resume-design.md

## Global constraints

No production deploy, remote D1 migrate, billing changes, extra projects, new scheduled tasks, Work migration or arbitrary paid fallback. Keep feature branch pdftr/gemini-gateway-20261123 and existing provider settings.

## Review focus

1. Incorrect/missing Retry-After must not make a hot retry loop; the agent clamps wait windows.
2. Completed, deleted, expired or other worker's running jobs cannot be deferred without the right token.
3. Polling must not claim a queued job before deferred_until, must reclaim it once due.
4. A job waiting through agent restart must retain state in D1.
5. A previously successful translation after one recoverable 429 must not be wrongly deferred.

---

### Task 1: D1 durable defer lifecycle

**Files:** Create worker/migrations/0018_quota_deferred_jobs.sql. Modify worker/schema.sql and worker/src/index.ts; create worker/tests/jobDeferralRoute.test.cjs; update worker/package.json.

**Interfaces:** Produces deferral endpoint `POST /agent/jobs/:id/defer` with `reason: "quota_exhausted"`, integer retry_after_seconds and exact worker_id/claimed_at lease identity, SQL-backed state transition. Claim path consumes `jobs.deferred_until`.

- [x] Write failing integration tests for auth, validation, post/defer state, not-before-due claim, expired public job, forged/stale lease, duplicate/finished defer.
- [x] Execute test to confirm RED for missing endpoint/migration.
- [x] Implement migration and route + atomic due-aware claim query.
- [x] Rerun test GREEN and full Worker tests/typecheck/build dry-run.
- [x] Commit staged changes and record evidence. (090aa3b)

### Task 2: PC router quota recognition and agent pause

**Files:** Modify pc-api-python/router.py, pc-api-python/main.py; create pc-api-python/tests/test_quota_defer.py.

**Interfaces:** Consumes Task 1 `/agent/jobs/:id/defer`; outputs sanitized `retry_after_seconds` and job transition, without other-provider fallback for confirmed shared quota 429.

- [x] Write failing mocked HTTP tests for 429 with Retry-After, absence/invalid/overflow, success reset; mocked agent path for final defer.
- [x] Execute RED.
- [x] Implement error classification and agent defer request after engine exit, skipping terminal failed when accepted.
- [x] Execute GREEN and regression suite, document page-cache uncertainty.
- [x] Commit and verify. (a1c5eaf)

### Task 3: Integration and release gate evidence

**Files:** Add bounded synthetic-only job simulation as test if tools allow; update docs/operations/*.

- [x] Verify migration SQL against actual SQLite, bundle Worker.
- [x] Confirm remote migration 0018 is PENDING, no deploy; worktree clean after documentation commit.
- [ ] Check source/version, write Drive checkpoint and raw conversation. (Remaining before reporting.)
- [x] Leave final E2E, Google project quotas, privacy notice and deployment open for future acceptance.
