# PDFTR ChatGPT SIWC Companion (local prototype)

**State:** the local translation protocol, quota guards, CLI and PDFTR/BabelDOC driver are implemented and mock-tested. **No real ChatGPT OAuth sign-in, plan usage or end-to-end translated PDF has been verified.** No production Worker/PC API changes.

## Architecture

`BabelDOC / pdf2zh-next (user's machine)` -> `http://127.0.0.1:18789/v1/chat/completions` -> `Companion` -> separately installed, authorized OpenAI `@siwc/local` -> public Responses API.

The local proxy converts text-only Chat Completions requests to the official SDK's `streamResponse({model,input,instructions})` interface, and returns completed Chat Completions JSON or SSE. The SDK itself enforces `store:false`, `stream:true` and terminal `response.completed`; do **not** proxy ChatGPT `backend-api`.

## Licensing and deployment restrictions

The official [OpenAI Sign in with ChatGPT DevKit](https://github.com/openai/sign-in-with-chatgpt-devkit) is licensed under the **Sign-in with ChatGPT DevKit Noncommercial License v1.0**. Its `@siwc/local` package belongs to the DevKit source tree, not the public npm registry. **We do not copy, vendor, install or redistribute its code in this repository.** Do not run or deploy the SDK for commercial development or public PDFTR hosting without the required separate license and integration approval. This project's independently authored protocol wrapper does not grant ChatGPT plan-sharing eligibility or SIWC permissions.

## Local-only setup (only if the SDK license and SIWC eligibility allow it)

Prerequisites: Linux desktop, Node.js 22+, unlocked Secret Service keyring, `secret-tool` (provided by `libsecret-tools`), and a separately built official SDK module at an **absolute** path. You must supply that module yourself if authorized; it is not installed by `npm install` here.

```sh
export PDFTR_SIWC_SDK_MODULE=/authorized/path/to/devkit/packages/local/dist/index.js
cd companion
node src/cli.mjs init-key        # Explicitly create OS-keyring encryption key
node src/cli.mjs login           # System browser, local OAuth/PKCE; user grants sharing
node src/cli.mjs status
node src/cli.mjs models          # Choose a slug returned for this account
node src/cli.mjs serve --model THE_RETURNED_MODEL_SLUG --port 18789
```

The CLI prints a path to a temporary **0600 local proxy secret file**; do not paste its contents into chat, version control or public web UI. The credential encryption key remains in the system keyring, and the SDK encrypts OAuth state inside the user-owned config directory. The server binds only `127.0.0.1`, requires a bearer token, and rejects requests with browser Origin headers. The SDK module and keyring are **not** provisioned in the current Xubuntu environment; live sign-in is not tested.

In another terminal, in a local Python environment with the pinned PDFTR `pdf2zh-next`, BabelDOC, fonts and other dependencies installed:

```sh
python3 companion/scripts/local_pdf_driver.py paper.pdf \
  --output ./translated-siwc \
  --endpoint http://127.0.0.1:18789/v1 \
  --api-key-file /path/printed/by/companion/proxy-secret \
  --check     # Validation only; no inference
# Remove --check ONLY when explicitly ready to consume ChatGPT plan usage.
```

The driver forces one native translator worker, disables ambiguous cross-account engine cache, keeps input PDFs untouched, checks final Japanese PDF/glossary via PDFTR's current quality gate, and publishes only successful output. Inference may still use multiple requests for the same PDF: **the default 8-call budget usually cannot translate a full paper**. Raise `--max-requests` only with deliberate measured limits and acceptance tests; the shared ChatGPT plan quota is not inferred from character or prompt-cache counts.

## Safety and testing

Default Companion limits: **8 unique inference attempts per server session**, 4,000 input characters/request, 30,000 total source input characters per process, and 64,000 output characters per request. Failed attempts consume the local counter. Requests are serialized and exact-match concurrent requests coalesce; completed responses are cached in memory keyed by ChatGPT profile ID, model and full normalized prompt. Cache misses and profile changes never automatically retry. Inference errors return non-retryable HTTP 403 to protect the native translator from hundreds of 429/5xx retries. Error bodies do not include submitted text or tokens.

```sh
npm --prefix companion test
python3 -m unittest discover -s companion/tests -p test_local_pdf_driver.py -v
```

Both protocols use synthetic model clients and local-only HTTP in automated tests. A separate offline Docker check validates the actual pinned PDFTR `SettingsModel` for the proposed driver; it does not test real PDF typesetting, SIWC scope, billing or live inference.

## Pending acceptance

- Obtain applicable SIWC licensing/hosting entitlement; use the approved SDK auth flow and an unlocked OS keyring on a user-controlled machine.
- Perform an interactive SIWC sign-in with explicit `chatgpt.tokens.use.direct` permission, model discovery, a single explicitly initiated inference, and actual usage measurement.
- Validate local PDF translation with official SDK end-to-end, final Japanese quality, specialized WPT glossary, inline math/vector fidelity and robust cancellation. Recheck the pre-existing unresolved radical-overbar regression on the 14-page test paper.
- Decide a safe account-specific persistent cache and per-document session budget before longer PDFs. The current cache is only in memory and the default cap is per Companion process.
- Do not route a public/multitenant PDFTR job through a user's SIWC subscription or deploy this branch to Cloudflare without separate approval.

See `../docs/superpowers/specs/2026-11-30-pdftr-chatgpt-siwc-companion-design.md`.
