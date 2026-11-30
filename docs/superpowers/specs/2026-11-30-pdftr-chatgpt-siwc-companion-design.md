# PDFTR — ChatGPT Plan Translation Companion (isolated design)

**Status:** approved direction for a private proof-of-concept; not production-ready.
**Source:** PDFTR release bfdcb0c (2026-11-30); original repo branch https://github.com/oligamiq/pdf2zh-web-translator/tree/feat/siwc-local-companion-20261130.
**Goal:** enable PDFTR's extracted text to be translated with an eligible user's authorized ChatGPT plan, without placing subscription credentials on the shared PDFTR Worker or public PC API.

## Boundaries

- Keep existing PDF parser, BabelDOC typesetting, Japanese/Chinese quality guard, Gemini and SiliconFlow fallbacks unchanged. No production deployment in this project.
- A user-controlled local or self-hosted Companion owns ChatGPT Sign in with ChatGPT (SIWC) registration, PKCE/loopback sign-in, encrypted/profile credential storage, and API requests.
- Use the official OpenAI SIWC DevKit @siwc/local when implementing auth. It validates identity, granted sharing scope and completion, refreshes tokens, and calls the public Responses API. Do not reimplement OAuth by scraping ChatGPT or handing its tokens to a shared service.
- The public PDFTR site cannot offer ChatGPT-plan translation as a multitenant SaaS merely because the OSS local flow works. Commercial/hosted use requires an applicable OpenAI approval path.
- For a remote user-owned VM, follow the official documented transfer procedure (complete sign-in locally; secure transfer; distinct host ID). Do not reuse a laptop host ID on a remote VM.

## Minimal slice on this branch

- Add an isolated, dependency-free Companion translation orchestration module usable with a trusted SIWC DevKit client object.
- Require explicit sharing permission, account-specific available model, cache namespace, per-job hard caps, sequential requests, and exact-match cached results.
- Keep common scientific translation rules and glossary stable before varying paragraph JSON to help prompt-cache reuse. The app-level dedupe cache is separate from provider-side prompt caching and guarantees no API call only for identical completed requests within its in-memory lifetime.
- Preserve source paragraph IDs and math placeholders. Fail closed on invalid/incomplete/empty responses, and never retry automatically on quota failures.
- Do not infer the ChatGPT plan's remaining quota or per-token credit cost from API cached-token numbers. Later acceptance requires actual usage measurements.
- Final PDF/glossary Japanese quality and vector-math fidelity must be enforced by existing PDFTR checks when real pipeline integration occurs. This slice alone does not validate a final PDF.

## Explicitly not done yet

- No live ChatGPT OAuth, connected account, browser callback, model entitlement or actual subscription-spending request.
- No PDFTR frontend login button, public Worker route, remote token proxy or BabelDOC pipeline integration.
- No Cloudflare mutation, release or public exposure.

## Official references

- https://developers.openai.com/siwc/quickstart
- https://developers.openai.com/siwc/token-sharing-open-source/sign-in
- https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference
- https://developers.openai.com/siwc/token-sharing-open-source/self-hosted-vms
- https://developers.openai.com/cookbook/articles/sign-in-with-chatgpt
- https://github.com/openai/sign-in-with-chatgpt-devkit
