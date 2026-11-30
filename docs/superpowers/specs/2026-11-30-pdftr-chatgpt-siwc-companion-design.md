> **Historical (2026-11-30):** The former official-DevKit auth adapter is superseded by `2026-12-01-pdftr-mit-siwc-plan-auth-design.md` and `../plans/2026-12-01-pdftr-mit-siwc-plan-auth.md`; do not treat its DevKit guidance as the current implementation.

# PDFTR — ChatGPT Plan Translation Companion (isolated design)

**Status:** local CLI/bridge/driver implemented; real one-page BabelDOC PDF end-to-end with synthetic Companion tested. Real SIWC OAuth and live model call not verified; not production-ready.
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

## Later native PDF integration safety gate (2026-11-30)

The actual pinned PDFTR engine can produce and publish a PDF even when many local OpenAI-compatible segments return HTTP 403 due an intentionally low one-request limit; the original Japanese/Chinese language quality check alone does not prove translation completeness (reproduced in a real one-page native run). The local bridge now exposes an authenticated, loopback-only `GET /v1/pdftr/status` with an ephemeral server instance ID and counters for successful/refused translation responses. The local PDF driver snapshots those counters before and after the native subprocess, and refuses to publish staging output if the process restarted, no successful responses occurred, or any rejections occurred. This was verified RED/GREEN with the same actual one-page PDF and synthetic AI, and is independent of ChatGPT plan entitlement.

HTTP socket cancellation propagates AbortSignal into the separately installed SDK. Coalesced identical calls share the same upstream inference without allowing one lost waiter to cancel active peers. ChatGPT profile changes during or before inference reject stale output before caching. Normal one-page PDF acceptance passed with six actual synthetic inference calls, seven HTTP responses, a matching radical overbar, and no CJK compatibility ideographs. Existing 14-page real-provider formula quality regression remains open.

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
