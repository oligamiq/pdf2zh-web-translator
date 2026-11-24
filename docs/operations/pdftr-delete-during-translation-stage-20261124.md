# PDFTR deletion/write race: staged investigation, implementation and tests

Date: 2026-11-24 JST. User original instruction: `Continue`. This is a continuation of the previously approved staged Gemini 3.1 / encrypted cache migration; it does **not** authorize production cutover, billing, Cloudflare D1 migration or changes to retention.

## Root cause: deletion could be acknowledged while the translator still writes

- The private PC API `/internal/files/:id/delete` originally called synchronous `purge_job_cache`, `rmtree` and removed the router state, then returned HTTP200. The PC `agent_loop` was concurrently consuming `do_translate_async_stream` and could continue creating PDF output, SQLite plaintext or an encrypted archive **after that HTTP200**. The Worker deleted D1 `deleted_at` only *after* private deletion, but this was not a write barrier for the active agent.
- The Worker did not block a queued job's `/agent/claim` until the backend deletion call had finished. Consequently, even a queued job could race with cleanup.
- Returning HTTP200 immediately on a running translator was a false deletion confirmation, a data-retention and user-trust problem. This is a source-level fault analysis and tested mock concurrency flow, **not** a claim that a real user suffered data loss or leakage.

## Staged implementation: fail closed and request cancellation

1. PC agent tracks claimed active job IDs, a cancellation flag, and an asyncio completion event within the existing single PC service process. A private deletion request for an active job marks cancellation, marks its internal router state, and waits up to **5 seconds** for the agent to finish. If still active, return **409**, not deletion success.
2. A canceled router refuses any **new** provider HTTP request with 409. The agent checks cancellation before selecting each engine, on every emitted translation progress event, and after the stream terminates; the job cannot be incorrectly marked success.
3. Once the PC agent finishes its failed/canceled processing and exits that job, it locally erases files and job-scoped cache even if the original DELETE HTTP request disconnected. The agent sets the completion event after local cleanup. This does not guarantee a synchronous stop for third-party native worker threads that are already running; that remains a release risk.
4. Authenticated Worker `DELETE /jobs/:id` and receipt-authenticated `DELETE /public/jobs/:id` first set `status='deleting'` (with `progress_phase='deleting'`) **before** calling the private PC deletion service. This durable D1 tombstone excludes them from future queued claims and stops running job status updates. The current private service returning 409 produces HTTP **202** `status='deleting'`, not false HTTP200. A later repeated DELETE may finalize `status='deleted'`/`deleted_at` only after PC returns HTTP200.
5. If the private cleanup fails, D1 keeps the `deleting` tombstone and responds with an error. A later user retry can complete the cleanup. No existing D1 migration or new cron/automation is required.

## RED then GREEN / fresh verification

- `pc-api-python/tests/test_agent_quota_integration.py`: RED for missing `ACTIVE_JOB_IDS`, then GREEN after introducing tracked active lifecycle; RED for missing `ACTIVE_JOB_DONE`, then GREEN after wait support; synthetic streaming agent test caught absent log fixture directory, fixed fixture; later RED when remote DELETE disconnected mid-process and input remained, then GREEN with agent finally cleanup. Additional test verifies active writer is not prematurely acknowledged as deleted, and that waiting DELETE succeeds only after agent finish.
- `pc-api-python/tests/test_quota_defer.py`: RED when canceled router still returned HTTP200 and actually made the provider call; GREEN with early HTTP409 and **zero** outgoing provider requests.
- `worker/tests/jobDeferralRoute.test.cjs`: RED when DELETE returned 502 because queued D1 job had not been tombstoned, GREEN after durable `deleting` status and 202 pending, retry returning 200 after backend reports successful removal. Public receipt deletion passed a separate HMAC-authenticated test with its own SQLite fixture. At each backend deletion invocation the test verifies D1 status is already `deleting`, and `/agent/claim` cannot reclaim it.
- Final full tests: Python unittest **31/31**, scripts **3/3**, Worker npm test groups **6+9+5+8+7 = 35/35**, Python compileall, Worker dry-run build and `git diff --check` all green. Remote D1 read-only migrations list still reports `0018_quota_deferred_jobs.sql` **PENDING**.
- All tests used synthetic data, localhost/mock backend calls or source code. No live PDFTR service, personal user content, Google provider calls, paid model, Secrets, or external Cloudflare/D1 modification.

## Known remaining release blockers

- **Automatic D1 tombstone finalization is incomplete.** If a private DELETE timed out and the HTTP client does not retry, the PC agent can remove local files on cancellation, but D1 `status='deleting'` and `deleted_at IS NULL` remain. A durable automated finalization/reconciliation path must be implemented and verified before claiming complete deletion. For public jobs, receipt expiry after 24h can prevent another ordinary user-triggered retry; this is particularly important.
- Cancellation checks occur between translation generator events, not inside every worker thread used by BabelDOC/pdf2zh-next. A stalled or non-cancelable subprocess could remain active after a five-second wait; Worker will correctly return pending rather than lying, but real native thread termination has not been stress tested.
- `ACTIVE_JOB_IDS` is **process-local**. Multiple PC API processes or agent replicas could allow deletion on a different process from the live worker; distributed process/worker ownership and/or a durable cancel lease must be verified before scaling.
- The private API physical deletion is not a true atomic transaction with D1; a successful local wipe followed by D1 failure still needs reconciliation. Before production release, test real running service, crash at every boundary, 24-hour expiry, and eventual deletion confirmation.
- The existing 24-hour guest retention and weekly shared Free quota conflict remains unresolved. Actual Google AI Studio project billing/Free quota and real Gemini 3.1 multi-page PDF acceptance also remain open. No production rollout authorized.

## Source links (local repository paths)

- `pc-api-python/main.py`: active lifecycle, cancellation checks, synchronous delete acknowledgements and eventual local cleanup
- `pc-api-python/router.py`: reject post-cancel new LLM provider calls
- `worker/src/index.ts`: queued/running to deleting tombstone transitions on both user/public deletion routes
- `pc-api-python/tests/test_agent_quota_integration.py`, `pc-api-python/tests/test_quota_defer.py`, `worker/tests/jobDeferralRoute.test.cjs`: exact regression evidence
