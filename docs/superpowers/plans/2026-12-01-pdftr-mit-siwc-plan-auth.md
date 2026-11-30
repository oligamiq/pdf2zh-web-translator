# PDFTR independent MIT SIWC client integration

> Execute test-first on the existing isolated original-repo feature branch. No production deployment.

**Goal:** Replace the default noncommercial DevKit runtime dependency of the local PDFTR Companion with the independent MIT `chatgpt-plan-auth` 1.0.2 implementation, while keeping user-hosted auth and existing safe translation behavior.
**Architecture:** Node local Chat Completions bridge stays in place. Node CLI delegates sign-in, status, model catalog, token-refresh and Responses inference to a local Python helper process. Python uses the pinned MIT OAuth library, verifies OpenAI's JWKS signature itself, and stores credentials only in the Linux Secret Service. No shared-server tokens.
**Tech:** Node 22; Python >=3.10; chatgpt-plan-auth==1.0.2 (MIT, upstream commit 83505ca); httpx; cryptography; `secret-tool`; native PDFTR/BabelDOC.

## Task 1 — Audit and lock
- [x] Audit upstream LICENSE, PKCE/state/nonce, callback redirect URI, ID token validation gap, account catalog and refresh behavior.
- [x] Pin MIT package and cryptography dependency and ignore the isolated `.venv`.

## Task 2 — Secure local identity layer
- [x] RED tests: reject invalid ID-token signatures and wrong claims, do not persist token on failed validation.
- [x] Implement OpenAI JWKS-based RS256 validation, state+issued-client ID binding and account identity continuity.
- [x] RED tests: detect missing OS keyring, owner-only persistent host ID, no plain-text credential files.
- [x] Implement `secret-tool`/Linux Secret Service credential storage and OAuth loopback browser callback.

## Task 3 — Compatible model and streaming client
- [x] RED tests: explicit sharing scopes, no model suggestion fallback, no inference retries, `store:false` and `stream:true`, terminal response completion.
- [x] Implement Python commands for status/models/infer/login/disconnect and rotating token updates with same-host persistence.
- [x] RED tests: subprocess IPC failure/timeout/cancellation/sanitization, then implement Node Python client and switch default CLI.

## Task 4 — Verification and release boundary
- [x] Run Python unit tests with mocked SIWC HTTP and Node tests; perform synthetic real-PDF driver smoke with genuine Node-to-Python worker and pinned BabelDOC container.
- [x] Confirm old official SDK is not imported by default, no tokens logged to stdout/stderr, no production mutation.
- [x] Record external library provenance and license limits and explicit no-Free-entitlement claim in README.
- [ ] Commit and push branch, verify remote SHA, readback Drive ACTIVE/project notes and raw conversation.

**Security limitations:** Code license MIT does not grant SIWC commercial hosted approval or ChatGPT Free subscription usage. No real OAuth without a human authorizing. Do not use ChatGPT cookies or `backend-api`.

## Current evidence / limitations

Independent client package `chatgpt-plan-auth==1.0.2` MIT SHA 83505ca, cryptography RSA/JWKS, owner-only Secret Service, per-host lock, verified signer token rotation, and account-scoped catalog were implemented with RED/GREEN tests. Current offline tests: Node 39 passed; Python 24 passed (before native acceptance); actual pinned one-page PDF trial through fake Python MIT-worker adapter in progress. `secret-tool` is still unavailable on host; real user OAuth/ChatGPT Free entitlement/AI quota untested. No Cloudflare deployment.

**2026-12-01 native final acceptance (synthetic):** Pinned Docker BabelDOC PDFTR real one-page run -> Node HTTP bridge -> Python subprocess -> synthetic model, 52 events, 7 HTTP successes, 6 unique fake Python model calls, 1 cache hit, 12,883 chars; math vector overbar geometry 33 source and 33 output drawings, PASS. This is not a live OAuth or ChatGPT inference test. Full tests/commit/push follow.
