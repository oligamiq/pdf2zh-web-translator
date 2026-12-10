# PDFTR Production Gemini Smoke: Deferred Outcome Classification

## Existing approved goal
Finish the earlier-approved 99%-stall and Gemini recovery by verifying genuine Gemini-only PDF translation and the deployed retry/defer behavior. Do not weaken the successful-PDF acceptance policy.

## Fresh root evidence
The true production Gemini upstream returned HTTP503. The PDFTR Worker/PC agent durably marked a synthetic job `queued` / `waiting_provider` and 900s defer, but the scheduled smoke script treated all nonterminal queued jobs as a five-minute `job_timeout`. Its GitHub workflow also automatically required `github.sha` to equal the backend's stale `GIT_SHA=6d053e3`, even though runtime source was updated by audited Docker overlays. Such a source-only SHA comparison gives false `route_assert_failed` after a real successful translation.

## Solution and acceptance criteria
1. Only `queued/waiting_provider` or `queued/waiting_quota`, with matching trusted Gemini route metadata and real provider request statistics, can be classified as `gemini_provider_deferred` (HTTP503) or `gemini_quota_deferred` (HTTP429). Reject missing route/counters, other-provider calls, invalid source/model, and forged phase. These are *failures of PDF completion* but accurately attributed, not successful output.
2. On a validated deferred state, stop smoke polling promptly, record concise actionable failure code, and retain strict bounded finally-cleanup + 403/404 receipt readback. Never claim E2E translation success without both real Japanese PDFs and provider evidence.
3. On manual/scheduled smoke, do not pin the arbitrary workflow source `github.sha` to deployed Docker `GIT_SHA`; only validate a backend SHA if the release caller explicitly provides `expected_git_sha`. Keep exact model, route, counters and translated-PDF validation.
4. Add RED/GREEN deterministic tests for the contract and a real local HTTP mock Worker exercising the production Node smoke script, including 503, 429 and verified deletion.
5. Commit isolated changes, test, then execute bounded real production smoke via GitHub's existing secret with the revised workflow. Remove the temporary tag/branch if unused. Do not mutate original dirty checkout or historical user jobs. Preserve any existing protection on default branch.

## Results
- Before: contract tests failing at missing deferred classifier and unconditional Git SHA pin.
- After: contract suite 10/10, separate actual-smoke simulated Worker suite 2/2; both classify accurately and verify deletion. Live production E2E still must distinguish external Gemini outage from code regression.
