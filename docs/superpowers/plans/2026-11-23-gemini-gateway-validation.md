# PDFTR Ollama → Gemini Gateway migration: staged implementation and measurements

## Goal and actual state — 2026-11-23
Owner goal verbatim: 「私はpdftrのollamaを置き換えたい」.
Feature branch: `pdftr/gemini-gateway-20261123` from the earlier un-deployed Gemma4 branch `af3d8dd`; original public PDFTR production remains unchanged. The prior direct Gemma4 attempt was never deployed.
New default public fallback uses protected central `gemini-worker-gateway`, not a Google project API key copied into PDFTR. Each new Google project still uses one `GEMINI_API_KEY_<ALIAS>` Secret in the central gateway.

## Architecture
Xubuntu PC Python PDF translator → per-job router (`pc-api-python/router.py`) → `https://pdftr.oligami.workers.dev/internal/gemini/v1/chat/completions` with dedicated PDFTR relay Bearer → PDFTR Cloudflare Worker → internal `GEMINI_GATEWAY` Worker-to-Worker Service Binding → central Gemini Gateway with a distinct gateway Bearer token → Google official OpenAI-compatible Gemini API.
Public PDFTR provides `PDFTR_GEMINI_PROXY_TOKEN` and `GEMINI_GATEWAY_BEARER` as two distinct Secrets; the latter must never be given to PC/D1/client. The Gemini Gateway supports separately prefixed SHA256 client hash Secret `GATEWAY_CLIENT_SHA256_PDFTR` to avoid modifying old DSH `CLIENTS_JSON`.
Existing personalized LLM provider settings and existing PDFTR job schema unchanged. `siliconflow_free` remains the explicit final fallback. Service-binding and bearer credentials are required or the fallback job admission fails closed.
Current candidate `gemini-3-flash-preview`, provider tuning reasoning_effort=low and timeout=120sec; current gateway 3 rpm,30 rpd,concurrent1 for this new Google project. Current one-project total capacity is not sufficient for many PDFs.

## Fresh local/regression tests
- `worker/tests/geminiRelay.test.cjs` 4/4 PASS: bad auth, SSE response streaming, no header/token leak, 429 Retry-After preserved with no auto retry, method/media checks, sanitized 502.
- `worker/tests/geminiRelayRoute.test.cjs` 1/1 PASS: actual bundled Hono Worker route sends authorized request through mock service binding and refuses bad token.
- `worker/tests/publicFallback.test.cjs` 8/8 PASS: URL credential isolation, exact endpoint and no domain spoof, Gemini Gateway identity, low reasoning and 120sec provider tuning, absent required relay credentials fail closed, legacy Ollama handling and SiliconFlow unchanged.
- Full isolated PDFTR Worker workspace tests PASS; `npm run test:python` 3/3 unittest + extraction cases PASS; frontend TypeScript `typecheck` PASS; Wrangler 4.166.0 PDFTR Worker `deploy --dry-run` PASS 202.15KiB and bindings DB/PC_API_VPC/GEMINI_GATEWAY.
- Root `npm test` orchestrated through Turbo FAILED: one run terminated a subprocess with SIGSEGV; one serial run hit existing Vinxi Nitro preregistered client manifest ENOENT. Frontend alone `npm --workspace frontend run build` repeats the missing manifest error; cannot claim overall build PASS. Scope-specific checks DO pass.

## Actual synthetic translation against real deployed Google key
A temporary localhost-only dev Worker (127.0.0.1:8794), with a remote service binding to the actual deployed Gemini gateway, exercised `proxyGeminiChat`. Its `.dev.vars` used an ephemeral PDFTR token and a local-only existing DSH gateway Bearer for test; NOT deployed or exposed. No raw credentials written to Git/docs.
- Invalid proxy auth → HTTP401.
- First request with `max_tokens=256` returned a partial Japanese fragment, omitted `[REF-A]`, finish=`length` — not acceptable.
- With `max_tokens=1024`, `reasoning_effort=low`: HTTP200; Japanese text `磁界共鳴はワイヤレスでエネルギーを伝送します [REF-A]。`, marker retained, finish stop.
- SSE with same adequate settings: HTTP200, 4 SSE frames including `[DONE]`; generated `変圧器は磁気結合を介して電力を伝送します [REF-B]。`, marker retained, finish stop.
Temporary test dev server terminated; `.tmp/pdftr-gemini-smoke` including confidential `.dev.vars` deleted; port8794 CLOSED.

## Capacity / free tier blocker (read-only LIVE D1 measurements)
From `job_api_provider_snapshots` grouped by job with nonzero historical total_requests: 91 jobs, average 299.2 requests, max 20841; 56 jobs up to 3 requests, 6 jobs 4–30, 29 jobs more than 30 (14 jobs 31–100, 12 jobs 101–500, three above 500). 90 completed, one failed; 28 completed jobs needed over 30 requests. Counts may include retries, so not identical to minimal necessary calls, but conclusively demonstrate substantial usage and make 30 rpd/project insufficient for many existing jobs.
Current central Gemini project gateway quota is 3 requests/minute and 30 requests/day, shared by all clients, even if separate PDFTR client bearer has 3/30. This is a **local conservative cap**, and actual Google Free/project quotas must be confirmed, not assumed or bypassed by creating keys in same project.
Site now includes Google Free AI data-use disclosure on upload and both About pages; risks include Google use of submitted content and output for product improvement. Never send confidential/PII PDFs or auto-enable billing. Original public no-key conversion route has not been modified in cloud.

## Production release prerequisites
1. Determine policy compliant, sustainable per-document usage given Google actual quota and large PDF request counts, with no provider 429 quota hopping and no paid activation without approval.
2. Ensure front-end full build passes. Test end-to-end real small synthetic PDF conversion through the existing PC API and confirm output PDF, placeholders, layout, logs and retries; `pdf2zh_next` not installed on host PATH and true PDF E2E was not performed.
3. Create dedicated secrets securely, add Gateway `GATEWAY_CLIENT_SHA256_PDFTR` (hash only) and PDFTR `PDFTR_GEMINI_PROXY_TOKEN` and `GEMINI_GATEWAY_BEARER`, verify no secret leakage and capability. Route remains protected by fixed bearer and Cloudflare internal binding.
4. Compare current production remote PDFTR config and prepare safe rollback. Deploy only after preflight and positive smoke. Do not overwrite existing personal provider settings.

CURRENT STATUS: IMPLEMENTED_AND_LOCAL_SMOKE_PASS; PRODUCTION_PDFTR_UNCHANGED; FULL_PDF_E2E_NOT_TESTED; FREE_QUOTA_AND_FRONTEND_BUILD_RELEASE_GATES_PENDING.
