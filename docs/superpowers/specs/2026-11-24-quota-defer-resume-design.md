# PDFTR Free quota wait and automatic resume — design

Date: 2026-11-24 JST. User verbatim: 「1 推奨でいい / 2 後でやる / 3 その時になったら頼む / てことで開発を継続して」. Prior referent: choose wait/preserve/resume for quota exhaustion, defer creating up to ten projects, defer final production decision.

## Intent and boundaries

Selected translation model: `gemini-3.1-flash-lite` via existing protected internal Gateway. Never pay, enable billing, create scheduled ChatGPT tasks or switch production Ollama without acceptance. If Gemini is empirically reliable, disable alternative-provider automatic fallback for the Gemini Free path. Handle quota exhaustion as a temporary pause rather than terminal failure.

## Evidence and risks

Current Worker claims `queued` jobs with D1; PC agent reports all exhausted engines as `failed`. The Python router currently drops upstream Retry-After and loops to next provider on 429. A D1 weekly quota 429 includes authoritative retry-after; no means to persist it per job. The PDF translation engine's cached intermediate pages across restarted processes has **not** been empirically verified; deferring and reclaiming a job does not yet prove resuming its exact finished text. Preserve DB job lifecycle/progress metadata and seek translation cache proof separately.

## Selected approach (assistant implementation ruling)

1. Use D1 `jobs.deferred_until` and `defer_count` added by additive migration 0018; retain original job ID, owner, input, provider snapshots, progress metadata. Existing agent polling recovers due jobs, no new cron.
2. Authenticated `/agent/jobs/:id/defer` accepts `{reason:"quota_exhausted",retry_after_seconds:integer}`; strict range 1..604800, 24 defer maximum; transition only `running` jobs whose `worker_id` and exact `claimed_at` match the current lease to `queued`, set `progress_phase=waiting_quota`, clear ownership lease, store due instant. Reclaim query and atomic claim require due instant reached. Expiry of public job still terminal. No unauthorized bypass or requeue after completion.
3. The Worker returns the exact lease timestamp in the job claim payload and validates it on the defer update; stale agents cannot defer a newly claimed successor run. Python router conveys 429 and Retry-After to translation engine when Gemini quota is exhausted instead of falling to paid or other providers. Agent uses the defer API on a confirmed 429 and preserves state. Other unrelated failures remain under existing behavior until standalone no-fallback acceptance work.
4. Guard for infinite/burst retries, bounded delays, and no late status writes after defer. Record provider usage; error text contains no API keys.
5. Separately test synthetic multi-page PDF E2E, partial-progress cache reuse, Google Free quota, rate limit and data-use disclosure. **No production deploy or remote schema apply during this development step**.

Alternatives rejected: a process-local `asyncio.sleep` (not crash durable), always immediate requeue (quota hammer), cron/ChatGPT automation (unneeded), or silent paid-provider substitution (violates zero billing).

Success: D1 job is not terminal on quota 429, due-time blocking is correct, agent polling recovers it automatically, malicious defer input fails closed, an eligible job can resume after wait; clear evidence of which part of PDF actually survives is required before claiming page-level resume.
