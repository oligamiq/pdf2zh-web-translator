# PDFTR ChatGPT SIWC Companion — preparatory slice

This directory contains **tested local translation orchestration**, not a completed ChatGPT login integration. No ChatGPT token, browser session, model request, or shared backend credential is required for these tests.

## Test

Run with Node.js 20+ (Node 22 used during development):

```sh
cd companion
npm test
```

## Existing slice

- `src/translationSession.mjs` expects an injected official `@siwc/local`-compatible object exposing `getSession()`, `listModels()` and `streamResponse()`.
- Authorization is mandatory: `getSession().sharing === true`. Only an eligible model listed for the selected account can run.
- `accountNamespace` must be an opaque **account-specific cache namespace**, not an access token or email.
- Consecutive paragraphs are grouped without splitting math spans; each output ID and supported math placeholder must survive.
- Default preflight caps: **8 requests/job**, **30,000 source characters/job**, **4,000 source characters/group**, **8 paragraphs/group**.
- Requests run sequentially. No automatic retry on failure, rate limit or bad model output.
- Local in-memory cache deduplicates identical completed requests, scoped by account, model, glossary version/entries, instructions and paragraph text.
- A cache hit avoids a new request **within this process**. These character caps are not token caps or guaranteed ChatGPT plan quota estimates; upstream prompt-cache hits also do not imply free usage.

## Pending integration (NOT ACTIVE)

1. Install or vendor the official OpenAI SIWC DevKit `@siwc/local` in a **user-controlled local process**, with its documented `createChatGPT` OAuth/PKCE loopback flow and protected local credential store.
2. Require the user to authorize `chatgpt.tokens.use.direct` explicitly and select one of the account's current model slugs.
3. Connect extracted BabelDOC paragraphs to the orchestration module, then pass exact ID-matched translations back to the PDFTR typesetter and existing Japanese/glossary/math quality checks.
4. Confirm real ChatGPT-plan quota accounting with a single explicitly initiated request before translating whole papers.
5. Design UI and local/VM transport, and review applicable SIWC/hosting approvals before any shared-website rollout.

**Never** forward ChatGPT OAuth tokens to the public PDFTR Worker, shared PC API, logs, browser storage or repository. Do not scrape ChatGPT web session cookies or call `backend-api` endpoints.

Official integration: https://github.com/openai/sign-in-with-chatgpt-devkit and https://developers.openai.com/siwc/token-sharing-open-source.

Detailed design: `../docs/superpowers/specs/2026-11-30-pdftr-chatgpt-siwc-companion-design.md`.
