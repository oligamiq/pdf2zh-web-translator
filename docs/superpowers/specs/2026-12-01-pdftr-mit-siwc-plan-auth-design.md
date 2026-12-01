# PDFTR MIT SIWC independent local plan authentication design (2026-12-01)

**Status:** isolated feature branch implementation and offline tests; real OAuth/Free entitlement pending. **Supersedes only the official-DevKit runtime dependency of** `2026-11-30-pdftr-chatgpt-siwc-companion-design.md`; the production boundary and published-output quality gate remain.

**Source user decisions:** Earlier user asked for Free ChatGPT support and independent libraries, then explicitly authorized continuing the independently MIT-licensed Python candidate: `おk。進めて`. No authorization to run live OAuth or deploy.

**Code provenance:** Upstream `guberm/chatgpt-plan-auth` MIT, PyPI version 1.0.2 Git release SHA `83505ca57fd490603cc52c216723a53d195f5a70`. It skips ID-token JWKS signature verification and leaves storage to callers. PDFTR adds strict RSA/JWKS/OIDC verification, Linux Secret Service-only credentials, owner-only durable host identifier, multi-process token-refresh lock, and no automatic inference retries. Hash-locked dependencies without vendor copies.

**Flow:** Node's existing authenticated IPv4 loopback OpenAI-compatible translation server -> short-lived isolated `python -I` worker invocation -> account-local user-owned OS keyring -> official SIWC dynamic OAuth or public Responses API. `getSession` must distinguish authenticated identity from `chatgpt.tokens.use.direct`. Model selection only from live account catalog (no speculative fallback). `streamResponse` must send `store:false`, `stream:true`, text-only input and wait for `response.completed`. User cancellation kills worker. Workers must not leak credentials to stdout or shared Worker/Cloudflare.

**Acceptance gates:** Signed-vs-forged OAuth tokens, callback state/nonce/issued-client ID, profile continuity, safe refresh token rotation, local keyring persistence, owner-only host/lock modes, no auto-retry, scoped model selection, no-sharing Free rejection, HTTP/Node/Python integration and prior local PDFTR native quality gate. These may pass with synthetic/local mock transports; they do NOT prove ChatGPT Free plan inference entitlement or actual PDF translation quality with the real model.

**Remaining:** No system keyring binary was installed, but a Git-ignored user-scoped copy and actual GNOME Keyring read/write/delete synthetic test passed. Real user sign-in was not authorized/performed; Free plan model catalog and inference remain unused, no production/browser UI changes. Commercially hosted SIWC requires separate applicable provider permissions. No DevKit source bundled.

## Local hardening and verified metadata (continued 2026-12-01)

OIDC discovery at `https://auth.openai.com/.well-known/openid-configuration` returned the configured issuer, official JWKS URI and token/authorization/revocation endpoints. `https://auth.openai.com/.well-known/jwks.json` returned four RS256/RSA keys during read-only inspection. No user identity obtained from this probe.

OAuth callback noise must not consume the active login attempt; ignore unrelated requests and wrong CSRF states until receiving a request with the correct state and code/error, or timeout. Node cancellation must not leave a Python process alive after ignoring SIGTERM: after a short grace period send SIGKILL. OS Secret Service lookup errors must be distinguishable from no matching credentials (fail closed), and user-scoped `PDFTR_SECRET_TOOL` must be supported to avoid sudo/global host mutation. A Free account that logs in without the sharing scope must receive a precise no-sharing status; do not advertise model inference as enabled. The actual OS keyring write/read/delete was validated with disposable synthetic data only.
