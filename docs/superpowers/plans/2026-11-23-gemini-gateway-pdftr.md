# PDFTR: replace public Ollama Cloud path with Gemini Gateway

## Verified existing system
- Public fallback configured in `worker/wrangler.toml` is snapshotted to D1 by `buildPublicFallbackSnapshots`; `pc-api-python/router.py` calls `{base_url}/chat/completions` using its credential.
- PC translation engine runs on Xubuntu, not in Cloudflare, and cannot use a Worker Service Binding directly.
- Both `pdftr` and `gemini-worker-gateway` are in the same Cloudflare account.
- Gemini Gateway is Access protected, uses Cloudflare Secret `GEMINI_API_KEY_nziq53`, and `gemini-3-flash-preview` generated live text and SSE.
- Nov 17 direct Gemma4 migration exists as local un-deployed commit; production remains on previous baseline.

## Isolated proposal and implementation plan
1. Add authenticated `POST /internal/gemini/v1/chat/completions` PDFTR Worker proxy. Verify a dedicated `PDFTR_GEMINI_PROXY_TOKEN` with constant-time compare, require JSON, use `GEMINI_GATEWAY` Cloudflare Service Binding to stream into Gemini Gateway with separate `GEMINI_GATEWAY_BEARER` Worker Secret.
2. Public fallback provider uses OpenAI compatible endpoint `https://pdftr.oligami.workers.dev/internal/gemini/v1`, model `gemini-3-flash-preview`, and PC-facing proxy token; preserve `siliconflow_free` final fallback and personally saved provider settings.
3. Isolate client credentials: gateway accepts optional `GATEWAY_CLIENT_SHA256_PDFTR` SHA256-only Secret, without modifying existing `CLIENTS_JSON` or any Google API key.
4. TDD and tests for proxy auth, passthrough JSON/SSE, no token leakage, legacy endpoint credential isolation; build/typecheck and synthetic translation smoke.
5. Do not deploy public PDFTR until quota volume, data-use disclosure for free Google API, and actual PDF output tests pass; preserve rollback path.

## Safety constraints
- Google project API key never leaves Gemini Gateway.
- Preserve Access, never enable Paid, never retry a Google 429 against another project as quota bypass.
- Existing user API providers unchanged; no Docker/Nix. No confidential PDF input during tests.
- 3 rpm / 30 rpd Google project gateway cap may be inadequate for complete PDFs and needs explicit review.
