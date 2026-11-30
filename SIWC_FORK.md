# PDFTR ChatGPT SIWC experiment

This is an **independent private copy** of PDFTR, based on the 2026-11-30 production release source `bfdcb0c`. The original PDFTR checkout, its dirty working files, and production Cloudflare/PC API deployment are not modified by this experiment.

Branch: `feat/siwc-local-companion-20261130`.

The first slice implements a mock-tested, quota-conscious translation boundary under [companion/](companion/) and records the proposed auth/runtime design under [docs/superpowers/specs/](docs/superpowers/specs/2026-11-30-pdftr-chatgpt-siwc-companion-design.md).

**Not enabled:** ChatGPT login, official OAuth credential storage, live subscription sharing, BabelDOC pipeline hook, Web UI integration and hosted SaaS rollout. Consult the Companion README before connecting real credentials.

```sh
cd companion
npm test
```
