# PDFTR MIT SIWC independent local plan authentication design (2026-12-01)

**Status:** isolated feature branch implementation and offline tests; real OAuth/Free entitlement pending. **Supersedes only the official-DevKit runtime dependency of** `2026-11-30-pdftr-chatgpt-siwc-companion-design.md`; the production boundary and published-output quality gate remain.

**Source user decisions:** Earlier user asked for Free ChatGPT support and independent libraries, then explicitly authorized continuing the independently MIT-licensed Python candidate: `おk。進めて`. No authorization to run live OAuth or deploy.

**Code provenance:** Upstream `guberm/chatgpt-plan-auth` MIT, PyPI version 1.0.2 Git release SHA `83505ca57fd490603cc52c216723a53d195f5a70`. It skips ID-token JWKS signature verification and leaves storage to callers. PDFTR adds strict RSA/JWKS/OIDC verification, Linux Secret Service-only credentials, owner-only durable host identifier, multi-process token-refresh lock, and no automatic inference retries. Hash-locked dependencies without vendor copies.

**Flow:** Node's existing authenticated IPv4 loopback OpenAI-compatible translation server -> short-lived isolated `python -I` worker invocation -> account-local user-owned OS keyring -> official SIWC dynamic OAuth or public Responses API. `getSession` must distinguish authenticated identity from `chatgpt.tokens.use.direct`. Model selection only from live account catalog (no speculative fallback). `streamResponse` must send `store:false`, `stream:true`, text-only input and wait for `response.completed`. User cancellation kills worker. Workers must not leak credentials to stdout or shared Worker/Cloudflare.

**Acceptance gates:** Signed-vs-forged OAuth tokens, callback state/nonce/issued-client ID, profile continuity, safe refresh token rotation, local keyring persistence, owner-only host/lock modes, no auto-retry, scoped model selection, no-sharing Free rejection, HTTP/Node/Python integration and prior local PDFTR native quality gate. These may pass with synthetic/local mock transports; they do NOT prove ChatGPT Free plan inference entitlement or actual PDF translation quality with the real model.

**Remaining:** Keyring binary is missing on the test host, real user sign-in is not authorized/performed, Free plan model catalog and inference unused, no production/browser UI changes. Commercially hosted SIWC requires separate applicable provider permissions. No DevKit source bundled.
