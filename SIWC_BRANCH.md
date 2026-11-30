# PDFTR ChatGPT SIWC experiment

This is a **feature branch in the original PDFTR repository**, based on the 2026-11-30 production release source `bfdcb0c`. The original PDFTR checkout, its dirty working files, and production Cloudflare/PC API deployment are not modified by this experiment.

Branch: `feat/siwc-local-companion-20261130`.
Original GitHub repository: https://github.com/oligamiq/pdf2zh-web-translator.

**User correction (verbatim, 2026-11-30):** 「あ、フォークって良い方は間違えた。普通にブランチ切るだけで良いよ」
**Implementation interpretation (assistant-derived):** Continue on a branch within the original PDFTR Git repository, not in a separate fork/copy. The previously created independent private repository is superseded and remains untouched pending explicit deletion authorization.

The Companion implements a local, quota-conscious Chat Completions-to-SIWC Responses bridge, owner-only Linux keyring crypto, an explicit sign-in CLI, and a local-only PDFTR/BabelDOC translation driver under [companion/](companion/). This uses independently authored code; the noncommercial OpenAI DevKit is not included. Details and pending acceptance are in the [design](docs/superpowers/specs/2026-11-30-pdftr-chatgpt-siwc-companion-design.md) and [Companion README](companion/README.md).

**Not verified or enabled in production:** actual user account OAuth, SIWC model entitlement, real ChatGPT usage, full translated-PDF quality acceptance, Web UI integration and hosted SaaS rollout. The local CLI can invoke separately installed, properly licensed official DevKit only after user-controlled setup. Consult the Companion README before connecting real credentials.

```sh
cd companion
npm test
```

**2026-11-30 local evidence:** Node unit/HTTP tests 33/33 PASS; Python driver tests 4/4 PASS; genuine pinned PDFTR native SettingsModel validation PASS inside offline Docker; genuine Python OpenAI SDK streaming and non-streaming Chat Completions transport to a local synthetic Companion server PASS. No user credentials, real inference or subscription quota consumed.
