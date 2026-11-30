# PDFTR — ChatGPT Plan Translation Companion (isolated design)

**Status:** local CLI/bridge/driver implemented and synthetic-tested; real SIWC OAuth, live model call and full PDF E2E not verified, not production-ready.
**Source:** PDFTR release bfdcb0c (2026-11-30); original repo branch https://github.com/oligamiq/pdf2zh-web-translator/tree/feat/siwc-local-companion-20261130.
**Goal:** enable PDFTR's extracted text to be translated with an eligible user's authorized ChatGPT plan, without placing subscription credentials on the shared PDFTR Worker or public PC API.

## Boundaries

- Keep existing PDF parser, BabelDOC typesetting, Japanese/Chinese quality guard, Gemini and SiliconFlow fallbacks unchanged. No production deployment in this project.
- A user-controlled local or self-hosted Companion owns ChatGPT Sign in with ChatGPT (SIWC) registration, PKCE/loopback sign-in, encrypted/profile credential storage, and API requests.
- Where legally permitted, rely on a separately installed official OpenAI SIWC DevKit `@siwc/local` for auth. It validates identity, granted sharing scope and completion, refreshes tokens, and calls the public Responses API. Do not reimplement OAuth by scraping ChatGPT or handing its tokens to a shared service. The DevKit uses a Noncommercial License v1.0: do not vendor or deploy it for business use without separate rights.
- The public PDFTR site cannot offer ChatGPT-plan translation as a multitenant SaaS merely because the OSS local flow works. Commercial/hosted use requires an applicable OpenAI approval path.
- For a remote user-owned VM, follow the official documented transfer procedure (complete sign-in locally; secure transfer; distinct host ID). Do not reuse a laptop host ID on a remote VM.

## Minimal slice on this branch

- Add an isolated, dependency-free Companion translation orchestration module usable with a trusted SIWC DevKit client object.
- Require explicit sharing permission, account-specific available model, cache namespace, per-job hard caps, sequential requests, and exact-match cached results.
- Keep common scientific translation rules and glossary stable before varying paragraph JSON to help prompt-cache reuse. The app-level dedupe cache is separate from provider-side prompt caching and guarantees no API call only for identical completed requests within its in-memory lifetime.
- Preserve source paragraph IDs and math placeholders. Fail closed on invalid/incomplete/empty responses, and never retry automatically on quota failures.
- Do not infer the ChatGPT plan's remaining quota or per-token credit cost from API cached-token numbers. Later acceptance requires actual usage measurements.
- The local PDFTR driver now calls existing PDFTR final Japanese/glossary checks after a successful native subprocess and only then publishes staged output. Actual end-to-end PDF typesetting, vector-math fidelity and WPT terms remain unverified; the existing 14-page math root-bar issue requires separate acceptance.

## 2026-11-30 implemented local protocol slice

- Independently authored `companion/src/chatCompletionsBridge.mjs`: authenticated IPv4 loopback-only Chat Completions JSON/SSE over a separately injected SDK Responses stream, after terminal completion. Supports text parts from real PDFTR engine, model+sharing permission checks, exact-match per-profile in-memory dedupe, sequential queue, source/input caps and no native retry-triggering 429/5xx. Pending queued requests abort after account switch or quota exhaustion.
- `companion/src/linuxSecretServiceEncryption.mjs`, `siwcRuntime.mjs`, `cli.mjs`: Linux OS Secret Service AES-256-GCM encryption, explicit initialization, separately loaded official DevKit, interactive sign-in/status/models/serve/disconnect commands. No SDK code bundled or actual login attempted; `secret-tool` not installed in current host.
- `companion/scripts/local_pdf_driver.py`: validates 0600 local proxy-key file and IPv4 loopback endpoint, uses pdf2zh-next OpenAICompatible translator, one worker, safe output staging and PDFTR Japanese quality gate. No public Worker/PC API changes.
- Test evidence: 33 Node tests and 4 Python tests PASS; native `SettingsModel` validated inside production-candidate Docker image with networking disabled; real Python OpenAI SDK JSON/SSE against local fake-auth bridge PASS. No actual PDF or ChatGPT quota inference was used.

## Explicitly not done yet

- No live ChatGPT OAuth, connected account, browser callback verification, model entitlement or actual subscription-spending request.
- No PDFTR frontend login button, public Worker route, remote token proxy or full real-PDF BabelDOC end-to-end validation. The local driver is implemented but not live-credential-tested.
- No Cloudflare mutation, release or public exposure.

## Official references

- https://developers.openai.com/siwc/quickstart
- https://developers.openai.com/siwc/token-sharing-open-source/sign-in
- https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference
- https://developers.openai.com/siwc/token-sharing-open-source/self-hosted-vms
- https://developers.openai.com/cookbook/articles/sign-in-with-chatgpt
- https://github.com/openai/sign-in-with-chatgpt-devkit
