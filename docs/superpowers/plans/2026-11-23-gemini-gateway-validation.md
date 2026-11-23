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

## PDFTR special trusted-client quota policy — 2026-11-23 update

USER VERBATIM: 「利用枠の問題を解決しようか。と言っても、pdftrのサーバからのアクセスを特別扱いするだけだけど」

ASSISTANT INTERPRETATION (separate from quote): Only the dedicated, authenticated PDFTR server receives a special policy removing the Gemini gateway's self-imposed per-client and per-project RPM/RPD counters, keeping ordinary DSH counters unaffected. The gateway still permits at most 2 concurrent PDFTR requests and honors Google upstream 429 with shared cooldown; no automatic 429 cross-project rotation. It does NOT increase Google project's actual rate limits. The current synthetic D1 results still demonstrate that a real large PDF could exceed Google Free limits.

IMPLEMENTED in central Gemini gateway branch feat/cloudflare-free-gateway, commit 8feec32e62247b6306ce961c207a9556b3de0da2: GATEWAY_CLIENT_SHA256_PDFTR activates a trusted app-pdftr client role, only with the correct PDFTR-specific Bearer SHA256 hash, not by a caller-supplied ID/header. The Durable Object skips local request counters for that client only; other clients and shared upstream cooldown remain limited. Full gateway node --test --test-concurrency=1 tests/*.test.js verified 49/49 PASS, code checks and Wrangler dry-run PASS. A workerd test issued 35 PDFTR requests while the mock project's normal per-day cap was just 2; then 2 DSH requests succeeded and its third returned 429. A separate test confirmed genuine upstream 429 remains in effect for both clients.

OWNER-ONLY SECRETS PREPARED LOCALLY: ~/.config/pdftr/gemini-gateway-bridge.json mode0600 on oligami-xubuntu holds a NEW dedicated gateway Bearer and separate PDFTR PC relay token; never echo or commit these. No old Google API keys or DSH Bearer were copied. To activate, install only SHA256 of gateway_bearer as Cloudflare Gemini Gateway Secret GATEWAY_CLIENT_SHA256_PDFTR, deploy special gateway code preserving all-traffic Access and workers.dev, and then configure PDFTR Worker GEMINI_GATEWAY_BEARER with the original dedicated gateway Bearer and PDFTR_GEMINI_PROXY_TOKEN with its separate PC relay token. The PDFTR frontend/Worker remains on a staged release branch and must pass its own full-PDF acceptance gate before public deployment.

DEPLOYMENT BLOCKER: Cloudflare API returned 10429 rate limit on secret-list preflight and again rejected wrangler secret put GATEWAY_CLIENT_SHA256_PDFTR (exit 1). The account is currently rate-limited; NO VERIFIED REMOTE ACTIVATION of the PDFTR privilege or newly generated Bearer. Do not claim it is active or that credentials were uploaded; the public site remains unchanged. Do not repeatedly poll or circumvent Cloudflare API throttling.

NEXT WHEN API RECOVERS: Controlled hash-only Secret registration; Cloudflare deployed Worker version readback; verify public anonymous Access 403; verify dedicated PDFTR Bearer and DSH ordinary quota independently; then configure PDFTR per-app relay credentials, resolve remaining frontend Vinxi/full PDF E2E gates.


## UPDATED 2026-11-24 — Gateway cloud activation after user re-login

USER VERBATIM: 「ログインし直した」.
Wrangler OAuth login recovered for the Cloudflare account. Gateway code 8feec32 deployed with version b97295a0-f465-4936-80f4-7ab3d14e1b3e, protected workers.dev URL and unchanged Access policy. The SHA256-only dedicated Gateway Worker Secret GATEWAY_CLIENT_SHA256_PDFTR successfully uploaded. Read-only remote Secret listing confirms CLIENTS_JSON, GATEWAY_CLIENT_SHA256_PDFTR, GEMINI_API_KEY_nziq53.
Actual remote Service Binding verification with a temporary localhost-only non-public proxy: missing Bearer GET /healthz HTTP401, dedicated PDFTR Bearer GET /healthz HTTP200, original DSH Bearer GET /healthz HTTP200, both GET /v1/models HTTP200 and 49 model entries. Anonymous public HTTP403 Cloudflare Access. Temporary proxy terminated and removed. Secret values never printed or committed.
Real PDFTR Bearer generation attempt blocked by tool safety checks and not retried via alternate paths. Model listing/auth positive does not establish actual live inference through PDFTR Bearer. 49/49 local tests (including 35 mock-upstream privileged calls and provider 429 cooldown) PASS. Google actual RPM/TPM/RPD unaffected.
NEW RELEASE STATUS: Gateway PDFTR quota exemption deployed and dedicated authentication successful; PDFTR public site still unchanged. PDFTR Worker still needs its separate GEMINI_GATEWAY_BEARER and PDFTR_GEMINI_PROXY_TOKEN Secrets, frontend Vinxi build fix, full synthetic PDF conversion acceptance and privacy release checks. User-generated credential file on Xubuntu is owner-only and intact. Gateway post-deployment documentation commit e486e5e753c945f34e5cd8d316dfccba169be94c.
