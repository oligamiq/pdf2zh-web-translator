# PDFTR ChatGPT SIWC experiment

This is a **feature branch in the original PDFTR repository**, based on the 2026-11-30 production release source `bfdcb0c`. The original PDFTR checkout, its dirty working files, and production Cloudflare/PC API deployment are not modified by this experiment.

Branch: `feat/siwc-local-companion-20261130`.
Original GitHub repository: https://github.com/oligamiq/pdf2zh-web-translator.

**User correction (verbatim, 2026-11-30):** 「あ、フォークって良い方は間違えた。普通にブランチ切るだけで良いよ」
**Implementation interpretation (assistant-derived):** Continue on a branch within the original PDFTR Git repository, not in a separate fork/copy. The previously created independent private repository is superseded and remains untouched pending explicit deletion authorization.

The Companion implements a local, quota-conscious Chat Completions-to-SIWC Responses bridge, Python MIT `chatgpt-plan-auth` 1.0.2 authentication with explicit JWKS signature validation and Linux Secret Service credentials, an explicit sign-in CLI, and a local-only PDFTR/BabelDOC translation driver under [companion/](companion/). This uses independently authored code; the noncommercial OpenAI DevKit is not included or required. Details and pending acceptance are in the [design](docs/superpowers/specs/2026-11-30-pdftr-chatgpt-siwc-companion-design.md) and [Companion README](companion/README.md).

**Not verified or enabled in production:** actual user account OAuth, SIWC model entitlement, real ChatGPT usage, full translated-PDF quality acceptance, Web UI integration and hosted SaaS rollout. The local CLI now defaults to independent MIT Python authentication; the old DevKit adapter has been retired. Consult the Companion README before connecting real credentials.

```sh
cd companion
npm test
```

**2026-11-30 local evidence:** Node unit/HTTP tests 33/33 PASS; Python driver tests 4/4 PASS; genuine pinned PDFTR native SettingsModel validation PASS inside offline Docker; genuine Python OpenAI SDK streaming and non-streaming Chat Completions transport to a local synthetic Companion server PASS. No user credentials, real inference or subscription quota consumed.

**2026-11-30 continued verification:** Real one-page PDFTR/BabelDOC translation through synthetic local Companion completed and published: 51 engine events, 6 distinct calls, 1 cache hit, 7 successful responses, 12,883 input characters; radical overbar geometry PASS, drawings 33/33, CJK compatibility glyphs 0. Negative actual native cap-1 test exposed partial-PDF publication with the old Japanese-only gate, then confirmed the new authenticated refusal-counter gate prevents publication. SDK cancellation/profile swap protected. Node 39 tests + Python 5 tests PASS; no real ChatGPT quota.

**2026-12-01 independent MIT update:** Replaced the default DevKit-dependent auth runtime with `chatgpt-plan-auth==1.0.2` (MIT). Python worker now verifies OAuth ID token JWKS signatures before keyring storage; retains verified account ID across refresh, serializes token rotation with a private Linux lock and sends non-retried, unsaved streamed Responses requests. Node-to-Python interface and Free/no-sharing refusal tested offline. No real account consent or Free quota measured; actual Secret Service CLI is missing on Xubuntu. See `docs/superpowers/specs/2026-12-01-pdftr-mit-siwc-plan-auth-design.md`.

**2026-12-01 end-to-end mock acceptance:** Real pinned PDFTR native one-page PDF typesetting through actual Node HTTP server -> independent Python subprocess worker using only synthetic replies PASSED: 52 events, 7 HTTP responses, 6 synthetic upstream calls, 1 cache hit, source/output radical top vector geometry PASS. No real ChatGPT account or plan usage.

**2026-12-01 continuation:** Official OIDC discovery/JWKS RSA keys verified read-only (no credentials). Scoped local `secret-tool` extracted in ignored runtime without sudo; actual GNOME Keyring check, status disconnected, and synthetic store/read/delete verified. OAuth callback now ignores unrelated/wrong-state first requests; cancellation escalates SIGTERM -> SIGKILL if helper ignores graceful termination; user-scope missing-plan-sharing status distinguished; all with RED/GREEN regression tests. No real account login, Free model entitlement or quota was used. Refer to `companion/README.md` and current plan.
