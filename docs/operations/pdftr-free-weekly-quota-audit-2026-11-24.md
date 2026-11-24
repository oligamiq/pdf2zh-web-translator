# 2026-11-24 — COMPLETED BOTH API ROUTES 10X EACH: USER CORRECTION EXECUTED

USER ORIGINAL VERBATIM: 「何故やってない。やれ」
ASSISTANT PROCESS ERROR: Earlier 10x-per-model trial exercised ONLY native Google generateContent. The follow-up merely added API path labels in table and DID NOT execute the missing 10x compatibility-side test. This turn corrected the actual experiment gap by executing 10 REAL Google OpenAI-compatible chat/completions calls PER model, preserving original Gateway and no new deployment.

MATCHED CONDITIONS IN BOTH REPEATED COHORTS: Gemma4 26B gemma-4-26b-a4b-it and 31B gemma-4-31b-it, 10 sequential requests each per API route, model alternating, synthetic technical English-to-Japanese translation prompt, nonstream, max_tokens=256, per-call timeout55s, >=5s between calls. The native20 and compatibility20 tests were at different time windows and are not a simultaneous randomized comparison. Independent ten-provider quota project pool NOT configured or verified; all tests used existing one remotely configured project with protected dedicated PDFTR bearer.

COMPLETE 40-CALL TABLE (HTTP codes for every API path explicit):
- OPENAI_COMPATIBLE /v1beta/openai/chat/completions: 26B n10, HTTP200=3, HTTP502=0, HTTP503=7, client_timeout=0, 3/3 HTTP200 texts contained literal <thought>, clean usable Japanese translation=0. 31B n10, HTTP200=2, HTTP502=0, HTTP503=7, client_timeout=1 (55s), 2/2 HTTP200 texts contained literal <thought>, clean usable Japanese translation=0. Four of five HTTP200 ended finish_reason=length, remaining one=stop but included thought.
- NATIVE /v1beta/models/{model}:generateContent: 26B n10, HTTP200=0, HTTP502=4, HTTP503=6, timeout=0, clean Japanese=0. 31B n10, HTTP200=0, HTTP502=1, HTTP503=9, timeout=0, clean Japanese=0. Native502 may be upstream502 OR adapter malformed native success; safe error did not distinguish. HTTP503 corresponds to sanitized Gateway upstream_error, not quota429. Both cohorts saw zero429.
- Median failure-or-success time: compatible26B 787ms; compatible31B 6014ms; native26B 970ms; native31B 814ms. These are NOT successful inference latencies. Compatible 26B 200 times 6215/6149/6292ms, compatible31B 200 times22522/31858ms.
- Isolated earlier native31B nonstream HTTP200 (~33992ms, genuine correct Japanese translation) is a different test and NOT added to the new native 0/10 denominators.

SOURCE EVIDENCE: Central Gemini Gateway /mnt/hdd/projects/gemini-worker-gateway on feat/cloudflare-free-gateway HEAD 056647fd6b4d1edb1d5a2a805b96d0f5b6ef41ca. 20-row OpenAI-compatible raw JSONL at docs/experiments/gemma4-openai-compatible-10x-evidence-20261124.jsonl. 20-row native raw JSONL at docs/experiments/gemma4-native-10x-evidence-20261124.jsonl. Written complete protocol-explicit comparison at docs/experiments/gemma4-openai-vs-native-10x-comparison-20261124.md. Full Gateway npm test60/60 PASS after commit, worktree clean.

DEPLOYMENT SAFETY: OpenAI-compatible test used old live Gateway b97295a0-f465-4936-80f4-7ab3d14e1b3e at 100% throughout, via local-only Wrangler dev remote Service Binding proxy127.0.0.1:8800. Authorized health200/anonymous401; user bearer only in Node process memory, provider API key only in remote secret. After 20th call, local proxy and orphan workerd listener terminated, port8800 CLOSED, temp source/config deleted; remote deployment still old100%, public anonymous Cloudflare Access /v1/models HTTP403. No public PDFTR Ollama switch, Cloudflare Secret/worker deployment, 10-provider pool creation, billing tier or weekly D1 Free cap change.

CONCLUSION: In these short-window tests, compatibility route yielded 5/20 HTTP200 vs native0/20, but both had 0/20 clean Japanese translation outputs under raw current client expectations. Gemma4 14,400 RPD is not proven practical PDFTR delivery and must not set Free-weekly shared capacity. A small short-window cohort cannot establish universal provider SLA. Do not confuse HTTP200 availability with translation acceptance.
STATUS: USER_REQUESTED_MISSING_OPENAI_COMPATIBILITY_10X_TRIAL_NOW_ACTUALLY_EXECUTED; COMPLETE_40_CALL_PROTOCOL_LABELED_COMPARISON; PRODUCTION_UNCHANGED.
---
# 2026-11-24 JST CURRENT — Real repeated native Gemma4 API stability experiment (10 each)

USER VERBATIM: 「10回とかやって安定性を確認してみて」

Action: Existing protected Gateway native adapter (Cloudflare uploaded native version 4094c8d5-c69d-440c-9065-295575822b56) was temporarily attached to original production version b97295a0-f465-4936-80f4-7ab3d14e1b3e with old at 100% and native at 0% ordinary traffic, selected only through private localhost 127.0.0.1:8799 Service Binding and fixed version override header with existing dedicated PDFTR bearer loaded in memory. Google project API key retained solely in Cloudflare Secret; no public preview access. Auth health 200; anonymous health 401. Native generateContent with same short English technical-to-Japanese translation phrase for exactly 10 serialized calls on each model, alternating, stream=false, max_tokens=256, 5-second spacing, 55-second request deadline.

REAL RESULTS: Gemma4 26B: **0 HTTP200 /10; 4 HTTP502, 6 HTTP503; 0 HTTP429; 0 timeout; median latency 970ms (failures)**. Gemma4 31B: **0 HTTP200 /10; 1 HTTP502, 9 HTTP503; 0 HTTP429; 0 timeout; median failure latency 814ms; max 30350ms**. 20 of 20 calls returned sanitized upstream_error and NO successful Japanese translation. 15 provider non-2xx 503; 5 HTTP502 statuses might originate from Google upstream or native-adapter invalid-response conversion and cannot be attributed without safer diagnostic differentiation. These failure latencies are NOT generation latency. Earlier separate native 31B one-off HTTP200 after33992ms remains valid historical positive evidence but not reproducible in the 10-attempt series. This is a short-interval, tiny sample, not a proof of universal 0% success probability; nevertheless it decisively fails any reasonable production PDFTR acceptance criterion for this tested environment.

SOURCE-OF-TRUTH RAW MEASUREMENTS: /mnt/hdd/projects/gemini-worker-gateway/docs/experiments/gemma4-native-10x-evidence-20261124.jsonl (20 sanitized per-attempt rows); analysis report docs/experiments/gemma4-native-10x-report-20261124.md; central Gateway commit f279443a01affdc64684401db9c0c2de07771b04. No credentials preserved.

CLEANUP VERIFIED: Old production Gateway b97295a0-f465-4936-80f4-7ab3d14e1b3e restored ALONE 100% by Cloudflare versions deploy; private Wrangler proxy and orphan workerd shut down; port8799 CLOSED, temporary proxy code removed; public anonymous /v1/models HTTP403; Gateway Git clean and post-record full 60/60 tests passed. PDFTR public fallback remains Ollama, no Free weekly cap/model/Secrets/project/billing modification. Candidate native version uploaded but inactive.

CONCLUSION: DO NOT count Gemma4 26B or31B nominal 14,400 RPD toward deliverable PDFTR weekly Free pool. Both models were 0/10 in this real-provider repeatability test. Need either different production model or separate evidence of provider stability and safe diagnosis of ambiguous 502; do not deploy based on a single earlier success.

STATUS: GEMMA4_NATIVE_10x_EACH_COMPLETED_WITH_ZERO_SUCCESS; PRODUCTION_RESTORED; PDFTR_CUTOVER_ACTIVE/PARTIAL.
---
# 2026-11-24 10:44 JST CURRENT — REAL Gemma4 native Google API test (Gateway 0% override)

USER VERBATIM: 「ネイティブAPIもチェックして」

LIVE REAL ENVIRONMENT: Central Gemini Gateway existing code version b97295a0-f465-4936-80f4-7ab3d14e1b3e kept at 100%; newly uploaded native Gemma adapter version 4094c8d5-c69d-440c-9065-295575822b56 attached temporarily at 0%, targeted ONLY from protected localhost 127.0.0.1:8798 Service Binding with explicit Cloudflare-Workers-Version-Overrides and existing dedicated PDFTR bearer. Remote Google API key remained in Cloudflare Secret, no secret value printed. Native flag GEMMA_NATIVE_ENABLED=true ONLY on 0% version. No new public URL/preview, no changes to PDFTR public translation or quota. Auth health200, anonymous401.

REAL MODEL RESPONSES (native Google generateContent or streamGenerateContent with Gateway OpenAI conversion):
- Gemma4 26B nonstream: HTTP502 upstream_error after 6424ms (provider HTTP502 vs conversion failure NOT disambiguated in this first response because safe error message not captured); no translation.
- Gemma4 31B nonstream: HTTP200 after 33992ms; Japanese translation EXACT 「磁気共鳴ワイヤレス電力伝送」 for English magnetic resonance wireless power transfer; OpenAI choices and usage returned, 14 input tokens, 10 output tokens, finish stop. This IS REAL positive native Google API inference.
- Gemma4 26B second nonstream: HTTP503 upstream_error safe message Gemini request failed after709ms; indicates upstream non-2xx, not internal limit_reached.
- Gemma4 31B streaming: HTTP503 upstream_error safe message Gemini request failed after813ms, no SSE output. Native SSE conversion remains UNVERIFIED with actual Google, though mock tested.

CONCLUSION: Gemma4 31B native API works for a single small translation, but is slow and exhibited provider503 on streaming; 26B failed twice; insufficient data to claim stability, throughput, successful long PDF or 14,400 RPD usable capacity. Comparing with previous OpenAI compatibility path: 26B HTTP200 once but thought-tag in visible output and 503 once; 31B 35s timeout. Model merits follow-up reliability acceptance, not Free weekly pool quota promotion.

ROLLBACK VERIFIED: Deployment restored to old b97295a0-f465-4936-80f4-7ab3d14e1b3e ONLY 100%, 0%-native version removed from active deployment. Protected proxy and child workerd terminated; port8798 CLOSED; ignored proxy files deleted; public anonymous /v1/models remains HTTP403. Cloudflare Secrets/vars/billing unchanged. Both projects git clean. Gateway detailed report committed ed251dd170e9c605a2bd156bf7eef02b23903b24, original code adapter remains opt-in and NOT active on production. Gateway npm test 60/60 PASS after restore. This does not complete PDFTR Ollama-to-Gemini migration.

STATUS: LIVE_NATIVE_31B_SUCCESS_ONE / 26B_502_503 / 31B_STREAM_503 / PRODUCTION_GATEWAY_RESTORED / PDFTR_CUTOVER_STILL_ACTIVE.
---
# 2026-11-24 08:12 JST — REAL Gemma 4 retry observations

USER ORIGINAL VERBATIM: 「Retry」.

A protected localhost Wrangler dev proxy called the DEPLOYED Cloudflare Gemini Gateway using the existing PDFTR dedicated bearer loaded in Node memory. Google project key stayed remote-only, no output of any credential, no publicly exposed proxy. The earlier blocked generation invocation was now accepted by the remote execution tool. Production Gateway release version b97295a0-f465-4936-80f4-7ab3d14e1b3e was unchanged before and after, so actual provider path is Google's OPENAI-compatible /v1beta/openai/chat/completions endpoint, not staged native generateContent adapter.

LIVE MEASUREMENTS: Authenticated /healthz 200; anonymous /healthz 401. Gemma4 26B first request max_tokens96 with synthetic technical English-to-Japanese translation prompt => 200 in 2999 ms, returned choices, but message.content started with literal <thought> and English reasoning; only its initial 100 chars collected, no final clean Japanese translation confirmed. Gemma4 31B same prompt => client TimeoutError at 35001 ms; NO HTTP response. Gemma4 26B second request stronger output-only prompt max_tokens512 => HTTP 503 in 804 ms with sanitized Gateway error upstream_error, distinguishable from coordinator limit_reached. This is real Google upstream non-2xx, not mock.

CONCLUSION: Gemma4 26B is API-accessible through OpenAI-compatible Google endpoint at least once; upstream 503 on next call, thought-text contamination and 31B timeout mean API availability/reliability/translation acceptance for PDFTR NOT confirmed. The very large 14.4K RPD is a nominal quota, not sustainable 10-project PDFTR volume proof. Existing staged native Gemma adapter remains local/not enabled, still requiring genuine provider test once delivered by a safe release method.

CLEANUP: parent and orphan workerd stopped; local port 8797 verified CLOSED; ignored proxy files deleted; production Gateway version unchanged; PDFTR public Ollama unchanged. Remote Gateway trial report source docs/GEMMA4_NATIVE_TRIAL_20261124.md committed ee42c9b on feat/cloudflare-free-gateway. No billing, secrets, production routing, model or weekly cap modifications.

STATUS: PROVIDER_26B_HTTP200_AND_HTTP503_CONFIRMED / PROVIDER_31B_CLIENT_TIMEOUT_35SEC / PDFTR_REAL_PDF_TRANSLATION_NOT_TESTED.
---
# 2026-11-24 LIVE GEMMA 4 VERIFICATION: BLOCKED BEFORE PROVIDER CALL

User original verbatim: 「実証して」
Gateway code branch feat/cloudflare-free-gateway local 3470321 feature-gated Gemma native adapter still has 60/60 mock tests from prior run, but real Google inference is NOT confirmed.
A private localhost-only Wrangler Service Binding proxy to production Gateway was started. Anonymous GET /healthz returned HTTP 401. Attempting authenticated live Gemma4 26B/31B synthetic text generation via the protected PDFTR bearer was stopped by remote tool's safety checks BEFORE running the command. No 26B/31B HTTP 200, failure, latency or successful API inference was observed this turn; no alternate method was used to evade block.
The proxy and child workerd were terminated, port 8797 CLOSED and ignored temporary source/config deleted. Cloudflare deployment list active b97295a0-f465-4936-80f4-7ab3d14e1b3e unchanged; PDFTR production remains Ollama.
Gateway docs/GEMMA4_NATIVE_TRIAL_20261124.md update commit 0e5d2ef records the exact safety block and cleanup. No production model, billing, secrets, daily/weekly limit or routing change. The user-requested real-world provider verification remains incomplete due to tool enforcement; do not present simulated 60/60 success as proof of real Gemma API working.
STATUS: LIVE_GEMMA_GENERATION_TOOL_BLOCKED / CLEANUP_VERIFIED / PRODUCTION_UNCHANGED.
---
# 2026-11-24 CURRENT — Gemma4 native API adapter staged in central Gateway

USER VERBATIM: 「どうにかして使えないか試してみて」

IMPLEMENTED AND STAGED IN GATEWAY, NOT PDFTR PRODUCTION:
- Gateway repo /mnt/hdd/projects/gemini-worker-gateway, branch feat/cloudflare-free-gateway, commit 3470321349a9caac001ba11d3674803ff3f0a5bd.
- When GEMMA_NATIVE_ENABLED is explicitly set to true, gemma-4-31b-it and gemma-4-26b-a4b-it requests use native Google generateContent or streamGenerateContent?alt=sse. Responses are adapted into OpenAI Chat Completions JSON or OpenAI SSE to preserve PDFTR's OpenAICompatible client.
- System/user/assistant text mapping, generation configuration, token usage, finish reasons, filtering of thought parts, optional stream usage, arbitrary SSE split and invalid response rejection tested. Unsupported tools/images are refused rather than sent unsafely. Existing Gemini models retain the existing OpenAI compatible route; default flag unset ensures no deployed Gateway behavior change.
- TDD tests intentionally failed before code and passed after fixes for native route, feature toggle, network CRLF SSE split, thought-only output and stream usage. Full Gateway npm test 60/60 passed, npm run check passed, Wrangler deploy --dry-run succeeded. Workerd/Miniflare native Gemini route simulations ran on real Worker runtime with mocked Google data.
- NO real Google Gemma4 generation performed this turn; the sole real provider API key is a non-readable Cloudflare Secret and earlier attempt to generate with dedicated PDFTR bearer was safety-blocked. Never bypass a blocked tool check or retrieve/expose keys. A protected authorized live validation path is still required for 26B and 31B, and actual PDF synthetic translation E2E remains pending.
- This is a local branch code capability, NOT a deployed production feature, NOT proof of Gemma4 service reliability, and NOT authorization to treat 14,400 RPD as PDFTR's achievable throughput.
- Original gateway project evidence: /mnt/hdd/projects/gemini-worker-gateway/docs/GEMMA4_NATIVE_TRIAL_20261124.md.
- No paid billing, PDFTR production routing, weekly Free numeric cap, Google project pool count, remote Secrets or deployments were changed.

STATUS: GATEWAY_NATIVE_GEMMA_STAGED_LOCALLY_AND_TESTED_60_OF_60; LIVE_GEMMA_API_NOT_VERIFIED; PDFTR_RELEASE_STILL_BLOCKED.
---
# GEMMA 4 API USABILITY INVESTIGATION — OFFICIAL ACCESS DOES NOT PROVE WORKING PDFTR ROUTE (2026-11-24 JST)

USER ORIGINAL VERBATIM: 「異様に多くて変なの。API呼び出しでまともに使えるんだっけ？」

CONFIRMED CURRENT SOURCE: Original uploaded MHT still shows Gemma 4 31B RPM 1/30, input TPM 5/16K, RPD 2/14.4K; 14,400 RPD is a displayed daily API requests limit (not image count), not observed successes. Two past requests in peak day is far below evidence needed for 14,400 successful daily completions.
GOOGLE OFFICIAL: https://ai.google.dev/gemma/docs/core/gemma_on_gemini_api?hl=ja explicitly supports gemma-4-31b-it and gemma-4-26b-a4b-it through the native Gemini API generateContent endpoint, with API key and text examples. https://ai.google.dev/gemini-api/docs/pricing lists Gemma 4 Free Tier input/output free of charge, paid model tier unavailable. Official support proves API interface exists, NOT reliability/availability/production service quality.
INDEPENDENT FAILURE REPORTS (NOT GUARANTEED UNIVERSAL):
- https://discuss.ai.google.dev/t/constant-500s-with-gemma/142215 reported Gemma4 31B generate API HTTP500 within quota, and later direct REST HTTP503/500 tests.
- https://discuss.ai.google.dev/t/gemma-4-on-the-gemini-api-every-request-with-an-image-returns-400-invalid-argument-since-1-nov/197258 (Nov 2026) described both Gemma4 image prompts returning HTTP400 but text-only continuing; user reports, not newly reproduced here.
- https://github.com/openclaw/openclaw/issues/68984 documents April 2026 incompatibility of Gemma4 with Google's OpenAI-compatible chat completions route, while native generateContent did work in that report. The GitHub issue is closed, and more recent compatible API behavior MAY have changed; do not claim definitive current lack of OpenAI support without fresh positive/negative probe.
- https://github.com/google-deepmind/gemma/issues/622 documents repeat-token collapse in long/structured generation, predominantly local runners; not sufficient proof of Google's current hosted inference behavior.
- Project's OWN previous 2026-11-18 tests: Gemma4 31B HTTP503, Gemma4 26B generation success; historic test results, sample count/format and latest uptime unknown.

CRITICAL CONFIRMED PDFTR GATEWAY INTEGRATION MISMATCH TO TEST:
- Real gateway code path: /mnt/hdd/projects/gemini-worker-gateway/src/handler.js line6 hardcodes UPSTREAM=https://generativelanguage.googleapis.com/v1beta/openai/chat/completions. It forwards the body unchanged as OpenAI Chat Completions.
- Gateway source src/model-discovery.js filters Google native models list for supportedGenerationMethods=generateContent. That does not prove those models support OpenAI compatibility.
- PDFTR backend pc-api-python/main.py uses an OpenAICompatible translation engine and expects OpenAI-like response/stream format.
- Consequently Gemma4 with the existing gateway is UNTESTED and could fail because Google's native Gemma4 endpoint is supported but the OpenAI shim may not be. A confirmed native-to-OpenAI adapter would be needed IF current OpenAI API endpoint fails; do not change infrastructure on this research task.
- Actual direct Gemma generation through the current protected PDFTR gateway WAS NOT performed this turn; prior attempt during gateway setup was blocked by tooling safety restrictions, do not bypass. No runtime success-rate or percentile latency proof. No billing/model/Secrets/deploy changed.

RELEASE CONCLUSION: Do not count Gemma4 14.4K nominal RPD into a guaranteed PDFTR Free weekly pool. Mark Gemma4 31B as experimental fallback only until authorized native and chat-compatibility text-only calls, bounded repeated translations, p95 latency, 429/500/503 failure rates, TPM, and output-quality acceptance pass. Gemma4 26B is a more plausible candidate because a prior native generation succeeded, but still needs same integration proof. Prefer an actually tested supported low-quota Flash Lite model for production if reliability is higher; do not silently switch without owner decision.

STATUS: OFFICIAL_GEMMA4_API_EXISTS; PRODUCTION_PDFTR_COMPATIBILITY_UNVERIFIED; HIGH_RPD_NOT_APPROVED_AS_REAL_CAPACITY.
---
# USER CHALLENGE AND REVALIDATION — GEMMA 4 14.4K RPD IS NOT IMAGE COUNT (2026-11-24 JST)

USER ORIGINAL VERBATIM: 「Gemma4は本当にその回数で合ってんのか？
画像とかを扱う関係で多く見えるだけでは？」

Original user-uploaded saved AI Studio MHTML was reopened and HTML table cells / header attributes were extracted from the exact file (not trusted from earlier summary):
- Snapshot time 2026-11-23 18:03:46 UTC, Free tier, Google project page.
- RPD table column tooltip explicitly reads Peak requests per day; RPM Peak requests per minute; TPM Peak input tokens per minute.
- Gemma 4 31B row: RPM 1 / 30, input TPM 5 / 16K, RPD 2 / 14.4K.
- Gemma 4 26B row: RPM 1 / 30, input TPM 5 / 16K, RPD 2 / 14.4K.
- The left number is peak 28-day observed usage, the right number is the displayed project rate limit. Neither model row is an image-count or image-generated-only metric. Header and row HTML confirm this unequivocally.
- Official Google reference https://ai.google.dev/gemini-api/docs/rate-limits distinguishes RPM, input TPM, RPD and model-specific IPM for image-generation models. Image inputs may consume input tokens but do not turn RPD into image count.
- CRITICAL CAPACITY CAVEAT: 14,400/day is a theoretical request ceiling, NOT realistic translation throughput. Input TPM 16,000 caps 24-hour total input at 23.04 million tokens/project (only ideal sustained throughput). For mean 5,000 input tokens/request, input-token constraint alone reduces ceiling to ~4,608 requests/day/project. For mean 10,000 input tokens/request, ~2,304/day. Image-containing prompts can consume input token budget faster. Actual time, response errors, provider availability, other clients and project contention reduce further.
- Google Developers forum reported Gemma 4 image input 400 INVALID_ARGUMENT failures since 2026-11-01 (https://discuss.ai.google.dev/t/gemma-4-on-the-gemini-api-every-request-with-an-image-returns-400-invalid-argument-since-1-nov/197258). User report, NOT independently reproduced here; does not change RPD semantics.
- The earlier 10-project 1,008,000 requests/week derived from 14,400 x 10 x 7 is a strict nominal upper bound under ideal independent-project daily RPD assumptions, NOT a PDFTR weekly quota recommendation or usable PDF translation capacity. Must size from measured mean/upper-percentile PDF translation prompt tokens, actual quota, and failure rate, and confirm number of independent active project quotas. Do not assume model is preferred over Flash Lite solely from huge daily RPD.
- Actual PDFTR source pc-api-python/main.py uses pdf2zh_next.high_level.do_translate_async_stream with OpenAICompatible translation engine; pc-api-python/router.py forwards chat/completions JSON and counts attempts. The snippet itself does NOT prove every PDF image is sent as an image input. Avoid conflating PDF input containing images with API image modality.
- No production model, week budget, deployed API keys or billing changed in this verification.

STATUS: SCREENSHOT_RPD_14.4K_CONFIRMED; NOT_IMAGE_COUNT; EFFECTIVE_PDFTR_CAPACITY_NOT_ESTABLISHED. REASON: TPM, request shape and actual provider behavior.
---
# CURRENT POOL SIZE DESIGN ASSUMPTION — 10 accounts (2026-11-24 JST)

USER VERBATIM: 「プールは10想定で」

ASSISTANT INTERPRETATION / GENERAL DESIGN:
- Target architecture is a pool with **10 Google accounts** as operator-supplied credentials, not the single key currently deployed. The user's design size of 10 is a requirement for the calculation; it is NOT an assertion that all ten have already been configured, that all accounts have independent Google Cloud quotas, or that their project ownership/permissions are verified.
- Compute total potential capacity from the confirmed set of independently quota-metered Google Cloud *projects*, not simply the count of accounts or API keys. Do not multiply a per-project limit for duplicate credentials mapped to the same project. Use only legitimate, authorized project access and normal provider limits; do not change billing or bypass enforced quota.
- Scenario when **all 10 accounts correspond to 10 independent eligible projects with the exact Free-tier limits in the supplied 2026-11-24 MHTML**, every project has the model, and no other traffic consumes its quota:
  * Gemini 3 Flash: 20 RPD x 10 = 200/day, theoretical 7-day ceiling 1,400 requests.
  * Gemini 3.5 Flash Lite: 500 RPD x 10 = 5,000/day, theoretical 7-day ceiling 35,000 requests.
  * Gemma 4 31B: 14,400 RPD x 10 = 144,000/day, theoretical 7-day ceiling 1,008,000 requests; 16k input TPM per project and past HTTP503 need evaluation.
- These are **theoretical maxima only** (not a guaranteed or approved PDFTR weekly setting). API provider RPD resets in Pacific time, PDFTR D1 weekly budget resets Monday 00:00 JST, so they are not aligned; RPM, input TPM, unavailable projects, 429, and competing DSH usage reduce actual deliverable capacity.
- **Explicitly retract the prior assistant arbitrary 50/50 per-service allocation recommendations of 70/week and 1,750/week.** Model PDFTR's one shared Free weekly cap using verified multi-project effective capacity. Count remaining live provider capacity via the gateway, fair-share other clients through actual scheduling/usage, avoid invented fixed 50% reserve.
- **Distinguish three statuses**: (A) target pool size 10 (confirmed by user); (B) actually configured project credentials now 1 (remote checked); (C) actually independent active provider quota domains still must be verified for all 10.
- Current gateway project choice can select other projects for later requests when present. When Google rejects a request with 429, gateway records cooldown but **does not reroute that same request**; transparent retry/rotation should not be claimed implemented. A PDFTR D1 global weekly count does not itself solve intra-day/provider rate limits.

RELEASE SCOPE: Numerical weekly cap, model selection, additional keys, secrets, billing, production deploy NOT authorized by this statement. Design based on ten, phase-in on actual verified projects rather than blocking all development on the current single key.

STATUS: TEN_ACCOUNT_DESIGN_ASSUMPTION_CONFIRMED; PRODUCTION_STILL_ONE_KEY; 10x FIGURES_SCENARIOS_ONLY; NO_CAP_APPROVED.
---
# CURRENT CORRECTION — Respect the existing gateway project pool (2026-11-24 JST)

USER VERBATIM: 「そのためのプールだろ」

Context: Responding to the assistant proposing an arbitrary fixed 50/50 PDFTR-vs-other-clients reservation from one Google project's Gemini model Free RPD. The user points out that the independently authenticated Google project pool exists precisely to select usable project capacity, rather than carving a static share out of a single key.

ASSISTANT CORRECTION / GENERALIZED ENGINEERING RULE:
- RETRACT both 70 requests/week and 1,750 requests/week as production recommendations; they were derived from arbitrary half-of-single-project capacity, not the effective capacity of a dynamically populated pool. Do not set these values in PDFTR_FREE_WEEKLY_REQUEST_LIMIT.
- Design PDFTR's ONE Free-users shared weekly pool from effective aggregate allowed capacity across CONFIRMED independent Google Cloud projects, not from a fixed share of one project. Keep actual provider/model RPM/TPM/RPD, ongoing other-client usage, temporal replenishment, and fairness in the capacity calculation. Duplicate keys from the same project count as one provider quota.
- An actually quota-exhausted provider key must be removed from eligible selection until permitted retry, without bypassing Google's rate limits. The PDFTR D1 weekly budget is a separate admission-control budget, not a native Google weekly quota.
- LIVE LIMITATION VERIFIED FROM CURRENT SOURCE AND REMOTE CLOUDFLARE SECRET NAMES: gateway project selection uses choose in src/quota.js, sorts by order among available projects; only ONE GEMINI_API_KEY_* remote project credential is currently configured. Therefore operational cross-project pooling is unavailable today.
- Authenticated PDFTR's localQuotaExempt bypasses gateway local per-project and per-client RPM/RPD accounting, but actual Google quotas still apply. Provider 429 sets cooldown and returns failure, rather than transparently retrying the same request with another independent project. With more projects, later requests may use another eligible project; same-request reroute on provider 429 is NOT implemented. No uninterrupted failover claims.
- The user-provided AI Studio MHT (Free project 2026-11-24) gives project/model rates, e.g. Flash Lite 500 RPD, but they cannot be multiplied by ten unless ten independent active Google Cloud projects are verified.
- Separate two layers: provider-level independent project pool in Gateway, and one budget shared by all PDFTR Free users in PDFTR D1. The pool does not automatically make the weekly budget unnecessary.
- No production model switch, config, Secrets, schedule, payment or routing changes authorized by this correction.

STATUS: FIXED_STATIC_50_50_RECOMMENDATION_WITHDRAWN; CURRENT_GATEWAY_HAS_ONE_PROJECT_CREDENTIAL; NO_NUMERIC_WEEK_CAP_APPROVED; NO_DEPLOY.
---
# CURRENT UPDATE — uploaded Google AI Studio MHTML evidence (2026-11-24 03:03 JST)

This section SUPERSEDES prior claims below that this project's current model Free limits remain invisible. The user supplied a full Chrome MHTML saved from AI Studio Rate Limit page at 2026-11-23 18:03:46 UTC / 2026-11-24 03:03:46 JST.
- Original filename: Rate Limit _ Google AI Studio.mht. The raw archived browser snapshot was inspected locally, not copied to Git or Drive because of account/session privacy.
- SHA256 of original: afd683d7a32be4ce0e2507b472a40f4ee5e04c66cc84d8d268a2db9df78cafde
- Snapshot project ID: gen-lang-client-0518395483; project display: Default Gemini Project; tier: 無料枠 (Free). The visible login label shares the gateway key alias but an API-key-to-project association is not independently verified through Google's backend.
- Table heading: モデルごとの最大使用量（上限 過去 28 日間 との比較）. Values BEFORE / are peak usage over the last 28 days, NOT current day remaining; values AFTER / are project/model Free limits.
- Model rows relevant to PDFTR (actual / means peak 28-day comparison):
  - Gemini 3 Flash (gemini-3-flash-preview; CURRENT staged PDFTR): RPM 3/5, input TPM 63/250,000, RPD 6/20.
  - Gemini 3.8 Flash: RPM 2/5, TPM 6/250,000, RPD 3/20.
  - Gemini 3.6 Flash: RPM 1/5, TPM 6/250,000, RPD 2/20.
  - Gemini 3.1 Flash Lite (gemini-3.1-flash-lite): RPM 2/15, TPM 6/250,000, RPD 2/500.
  - Gemini 3.5 Flash Lite (gemini-3.5-flash-lite): RPM 2/15, TPM 6/250,000, RPD 2/500.
  - Gemma 4 26B: RPM 1/30, TPM 5/16,000, RPD 2/14,400.
  - Gemma 4 31B: RPM 1/30, TPM 5/16,000, RPD 2/14,400.
  - Gemini 4 Hydrogen: RPM 0/5, TPM 0/250,000, RPD 0/20.
- Official model IDs from https://ai.google.dev/gemini-api/docs/models, and provider RPM/TPM/RPD application, project-level accounting, Pacific-midnight RPD reset from https://ai.google.dev/gemini-api/docs/rate-limits.
- Current-source math (unreserved theoretical weekly maximum): 20 RPD -> 140 requests/week; 500 RPD -> 3,500/week; 14,400 RPD -> 100,800/week. These maxima presume seven full days, no competing traffic, no hit on RPM/TPM, no provider issues, and must not be sold as guaranteed capacity.
- Recommended POLICY CANDIDATES, ASSISTANT DERIVATION NOT USER-APPROVED:
  - NO model change: preserve current Gemini 3 Flash and reserve HALF the day capacity for other gateway clients: PDFTR up to 10/day and 70/week; cannot serve many long PDFs.
  - PREFERRED IF QUALITY CHECK PASSES: choose existing Free-tier Gemini 3.5 Flash Lite (or 3.1 Flash Lite, same shown limits), then 250/day plus 1,750/week for PDFTR, reserving other 250/day for DSH and other clients; 15 RPM and 250k input TPM also apply. A weekly D1 cap alone cannot enforce 250/day: separate per-day burst guard is required before public cutover, and actual PDF translation needs model acceptance testing.
  - Gemma 4 26B/31B theoretical volume much higher, but input TPM 16k and historical Gemma 4 31B HTTP 503 live trial undermine choosing solely by headline RPD. Test reliability/translation quality and actual token sizes before an alternative model choice.
- Historical PDFTR D1 request distribution (91 jobs; 26 jobs >50 requests, 15 >100, 6 >250) makes per-job fairness necessary; no per-job numerical cap is approved yet.
- No Cloudflare Worker secrets, model config, billing, quota env vars or production translation routing were altered as part of this MHT inspection. The numeric policy above is a RECOMMENDATION, not enacted settings.

STATUS NOW: SOURCE QUOTAS VERIFIED FROM USER-SUPPLIED CURRENT MHT; POLICY RECOMMENDATIONS 70/WEEK ON EXISTING MODEL OR 1750/WEEK CONDITIONAL ON FLASH-LITE MIGRATION, BOTH REQUIRE DAILY GUARD; NOT DEPLOYED.
---

# PDFTR shared Free Gemini weekly capacity audit (2026-11-24 JST)

## User request and agreed scope
- User original verbatim: 「1をやろう」
- Previous confirmed decision: PDFTR (not Gemini gateway) owns ONE weekly budget shared by all PDFTR Free users.
- This audit is read-only research except authoring this document. It does not approve a numerical cap, model switch, billing change or production cutover.

## Observations confirmed on oligami-xubuntu
- Cloudflare deployed Gemini gateway Worker Secrets CLIENTS_JSON, GATEWAY_CLIENT_SHA256_PDFTR, and ONE GEMINI_API_KEY_* project credential; legacy PROJECTS_JSON absent. Listing only names does not expose keys. Additional API keys in the SAME Google project do not add provider quota.
- Gateway src/config.js defaults each environment-backed project to 3 RPM / 30 RPD and concurrent=1, a self-imposed local limit; NOT Google's actual account entitlement.
- Gateway dedicated PDFTR client skips the local project/client RPM/RPD accounting, retains concurrency and Google upstream cooldown. It cannot bypass Google provider rate limits.
- Staged PDFTR Worker PUBLIC_FALLBACK_LLM_MODEL is gemini-3-flash-preview; no production Gemini migration was performed in this audit.
- Read-only Google AI Studio browser quota dashboard at https://aistudio.google.com/rate-limit?timeRange=last-28-days: current authenticated browser session displays No Cloud Projects Available. Import chooser only showed no project candidates without a search term. The displayed account identifier does not contain the gateway key alias text, but the alias may not be an email. No Google account switch/import/project creation/billing change was committed.
- Read-only production PDFTR Cloudflare D1 aggregate from job_api_provider_snapshots, grouped by job with provider request count >0: 91 jobs; average 299.2, maximum 20,841; 56 up to 3 requests, 6 between 4 and 30, 29 over 30, 11 over 140, 8 over 210. Historical counts may include failed/repeated attempts and do not prove Gemini token usage.

## Authoritative external sources
- Google Gemini API rate-limit docs: https://ai.google.dev/gemini-api/docs/rate-limits — enforced project/model RPM, input TPM, RPD, potentially TPD; RPD resets midnight Pacific. Active per-project numbers only in Google AI Studio.
- Google API pricing: https://ai.google.dev/gemini-api/docs/pricing — Gemini 3 Flash Preview text Free Tier is free of charge; free input/output may be used to improve Google products. Pricing does not establish project's actual quotas or PDFTR privacy acceptance.
- Google model deprecations: https://ai.google.dev/gemini-api/docs/deprecations — gemini-3-flash-preview has no shutdown date announced in the referenced document but recommends gemini-3.6-flash as replacement. Model selection needs real Free eligibility, quality and current limits; no switch authorized.

## Previously supplied quota information — recovered from past conversation (2026-11-17)

### User's actual statement (verbatim)
- 「Gemma 4 31Bの枠が14.4kになってる」
- Context: the user was looking at Google AI Studio's Free model quota display. It was interpreted in the ongoing exchange as 14,400 requests/day (RPD) for Gemma 4 31B.
- This is historical firsthand evidence, and MUST NOT be described as 'never provided' in later discussion. It is not proof that the newly registered gateway API key belongs to the same Google Cloud project or that today's entitlement is unchanged.

### Earlier assistant-provided reference values (not fresh measurements or additional user quotes)
- Gemma 4 31B (gemma-4-31b-it): 30 RPM, 16,000 input TPM, 14,400 RPD. Only the 14.4k part was explicitly user reported; remaining parts were reported by the assistant's then-current research.
- Gemini 4 Hydrogen: 5 RPM, 250,000 input TPM, 20 RPD (prior assistant research, not a user-provided account quota).
- Earlier assistant also discussed Gemini 3 Flash / 3.6 Flash as 20 RPD, but there is no user-supplied current project/model-specific evidence. Do not treat this as an authorized production cap.
- The user discussed 10 Google accounts to estimate possible Hydrogen capacity. That was a planning premise, not proof of 10 distinct Cloud projects/API keys in the current gateway. Current gateway had only ONE GEMINI_API_KEY_* secret when queried.

### Correction to audit approach
- Before claiming 'the user has not supplied any numbers', search prior user statements, the project's existing experiments and historical checkpoints.
- Distinguish (A) historical user-observed numbers, (B) historical assistant research, (C) current project's active owner-facing entitlements, and (D) configured software guardrails; do not merge them.
- Gemma 4 31B does not share quota with the currently configured gemini-3-flash-preview model by assumption. Furthermore, 2026-11-18 historical tests recorded Gemma 4 31B generation HTTP 503 (availability concern); Gemma 4 26B did succeed. High RPD alone is not proof of dependable real PDF translation.
- Gemma 4 31B theoretical 7-day request ceiling at the historical figure is 100,800 requests before concurrency/TPM/other-consumer constraints. This is NOT a PDFTR budget recommendation or reserved capacity, and not a limit for gemini-3-flash-preview.

## Technical conclusion (assistant analysis, not user-approved numeric policy)
Setting an evidence-based weekly numerical limit remains BLOCKED because real Gemini project-specific Free RPM/TPM/RPD figures have not been retrieved. Do not substitute Gateway 30 RPD default, public anecdotes, model discovery or another project's quota. There is only one Google project credential currently; no independently verified larger pool.
PDFTR's existing weekly D1 counter limits aggregate admitted request attempts but does not enforce individual per-job fairness, daily provider capacity, or TPM. For actual model daily RPD L and a user-approved allocation share f, an illustrative weekly ceiling is 7 * floor(f * L). It is not a real reservation of Google's resources; without current actual quotas and observed non-PDFTR usage do not select L, f or a number.

## Next action
1. In Google AI Studio using the account owning the currently configured API key project, open the Rate Limit page; import that existing Google Cloud project by known project name/ID if missing; never create a project or enable Paid as a shortcut.
2. Record non-secret active Free RPM, TPM, RPD and observed usage for chosen translation model (gemini-3-flash-preview or a verified Free successor).
3. Choose reserve for other gateway clients, shared weekly PDFTR budget and per-job admission guard, accounting for DSH usage and historically large PDF request counts.
4. Only with a grounded numeric value, set PDFTR_FREE_WEEKLY_REQUEST_LIMIT as part of a controlled release alongside separate Secrets, synthetic full PDF, privacy notice and rollback.

STATUS: RESEARCHED / GOOGLE PROJECT NOT VISIBLE IN CURRENT AI STUDIO SESSION / NO NUMERIC CAP / NO PRODUCTION CHANGE.


[2026-11-24 REAL GEMINI FREE TRANSLATION CANDIDATES VIA EXISTING GATEWAY]
USER ORIGINAL VERBATIM: 「動作確認してみて」
SCOPE: Real Google OpenAI-compatible API via protected PDFTR Gateway and localhost remote Service Binding; synthetic MR-WPT English paragraph, no user PDF, no production Gateway/PDFTR route change. Gateway source report docs/experiments/gemini-translation-models-20261124.md and sanitized 5-row JSONL in /mnt/hdd/projects/gemini-worker-gateway.
OBSERVED: gemini-3.5-flash-lite 3/3 HTTP200, no thought leakage, 0.799–1.117s; gemini-3.1-flash-lite 3/3 HTTP200, no thought leakage, 1.063–2.077s. 3.5 changed Greek/symbol markup into LaTeX on this example; 3.1 preserved original literal η/k/E/V. gemini-3.8-flash 0/2, client timeouts at 55s default and 35s with low reasoning; do not claim Google HTTP error.
LIMITS: Only one short synthetic paragraph, not real PDF E2E; no sustained performance/Free quota confirmation. Current model still gemini-3-flash-preview in staged PDFTR code and production remains Ollama. No model switchover, quotas or Secrets changed.
STATUS: BOUNDED REAL PROVIDER API CHECK EXECUTED; MODEL SELECTION UNDECIDED; OVERALL PDFTR CUTOVER ACTIVE.
[END REAL GEMINI CANDIDATES]

[2026-11-24 JST — USER-SELECTED PDFTR TRANSLATION MODEL]
USER ORIGINAL VERBATIM: 「なら3.1で」
CONTEXT: User chose Gemini 3.1 Flash-Lite (gemini-3.1-flash-lite) from the 2026-11-24 real Google API trials as PDFTR's main Gemini translation model. This supersedes earlier proposed preference for Gemma 4 first, and the prior unapproved 3.5 Flash-Lite-primary comparison. Historical references to gemini-3-flash-preview are old branch/plan states, not the current desired model.
IMPLEMENTED IN STAGED CODE: worker/wrangler.toml PUBLIC_FALLBACK_LLM_MODEL set to gemini-3.1-flash-lite; matching public fallback test fixture and a config assertion added. Preserved dedicated PDFTR Gateway endpoint, credentials model, native SiliconFlow fallback, user custom providers, and existing routing code.
EXPERIMENTAL EVIDENCE: Real provider via protected Gateway OpenAI-compatible API returned 3/3 clean Japanese scientific translations with preserved η/k/E/V/13.56MHz; 3.1 Flash-Lite latencies 1.063–2.077s. This is one short synthetic paragraph, not production PDF acceptance.
RELEASE GATES UNCHANGED: NO Cloudflare production deployment or live public Ollama cutover. Must still verify actual PDF E2E, project-level RPM/TPM/RPD, chosen shared weekly and per-job caps, Free-only entitlement and privacy disclosure before rollout. No Paid or auto-recharge.
STATE: MODEL_CHOICE_APPROVED; STAGED_CONFIG_UPDATED; PRODUCTION_UNCHANGED.
[END USER MODEL SELECTION]
