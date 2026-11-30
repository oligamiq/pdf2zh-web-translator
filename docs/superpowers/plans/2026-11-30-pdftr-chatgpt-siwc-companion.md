> **Historical (2026-11-30):** The former official-DevKit auth adapter is superseded by `2026-12-01-pdftr-mit-siwc-plan-auth-design.md` and `../plans/2026-12-01-pdftr-mit-siwc-plan-auth.md`; do not treat its DevKit guidance as the current implementation.

# PDFTR ChatGPT SIWC Companion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement tasks step by step; TDD with fresh failing and passing tests.

**Goal:** Prepare a feature branch in the original PDFTR repository and a quota-conscious, mock-tested translation orchestration boundary for later official SIWC authentication and PDF pipeline integration.
**Architecture:** Original PDFTR Git repository, feature branch with isolated linked worktree based on clean production release; Companion translates paragraph groups only via an injected trusted @siwc/local-compatible client. Shared Worker/PC API never receives ChatGPT OAuth tokens.
**Tech Stack:** Existing PDFTR TypeScript/Python monorepo; isolated Node 22 ESM package with node:test; later official @siwc/local.
**Spec:** docs/superpowers/specs/2026-11-30-pdftr-chatgpt-siwc-companion-design.md

## Task 1 — Original repository feature branch

- [x] Verify release worktree clean and original checkout dirty paths untouched.
- [x] Create original PDFTR repository feature branch with isolated linked worktree.
- [x] Check origin and latest release ancestor.
- [x] Verify final push after Companion prep.

## Task 2 — Quota-conscious orchestration (test-first)

- [x] Add tests for grouping, per-job size/request limits and no calls on denied sharing/model.
- [x] Observe RED test result (module absent / expected failure).
- [x] Implement small dependency-free module; no credentials or network in tests.
- [x] Observe GREEN and verify concurrency remains sequential, no retries, cache scoping, placeholder preservation.
- [x] Commit, push and verify remote branch.

## Task 3 — Local integration implemented; account authorization and real PDF acceptance pending

- [x] Add independently authored local SDK adapter; separately load official @siwc/local and require OS keyring encryption. No SDK included in repository.
- [x] Provide interactive `login`, `status`, `models`, `disconnect`, and `serve` CLI commands (synthetic tests only).
- [ ] Verify actual official @siwc/local local browser OAuth and protected credentials after applicable license and account permission checks.
- [ ] Run model listing and a single explicitly authorized test inference; measure ChatGPT usage.
- [x] Define user-owned 127.0.0.1-only HTTP translation proxy and local PDF input driver; reject public multiuser token proxy.
- [x] Integrate local driver with pinned pdf2zh-next `OpenAICompatible` SettingsModel and existing Japanese quality gate, offline Docker settings validation.
- [x] Verify actual pinned BabelDOC end-to-end one-page PDF with synthetic Companion model, source/target radical geometry and Japanese/CJK text acceptance; measured six calls and one cache hit.
- [x] Add authenticated bridge success/refusal counters and fail-closed PDF publication gate; verify real native one-call quota exhaustion yields no published PDF and normal six-call translation still succeeds.
- [x] Forward HTTP-client cancellation into SDK and reject stale results after account switching, with deduplicated waiter safety.
- [ ] Verify actual SIWC model translation, detailed Japanese WPT terminology and full 14-page vector math fidelity; synthetic PDF tests do not prove these.
- [x] Implement per-process request/input limits, in-memory cache hit telemetry, safe identity switch and no 429/5xx retry loop at the local protocol boundary.
- [ ] Build user-facing PDFTR site login UI and account reauthorization flows if legally permitted, persistent per-account cache and completed end-to-end comparison.

**Release gate:** all Task 3 checks plus separate deployment authorization; this branch is not production.

**2026-11-30 evidence:** Node `npm --prefix companion test` 33 PASS, Python local driver 4 PASS, isolated Docker native `SettingsModel` PASS; pinned Python OpenAI SDK streaming and standard completion requests into local synthetic Companion PASS. Official SDK license Noncommercial License v1.0; no SDK code bundled. Xubuntu host lacks `secret-tool`, so live OAuth is intentionally unverified. No deployment.

**2026-11-30 continuation evidence:** Node 39 PASS, Python 5 PASS, real one-page PDF native synthetic test PASS (51 events, 7 HTTP success, 6 SDK calls, 1 cache hit; overbar geometry PASS; CJK compatibility codepoints0); native quota cap1 test RED exposed partial-PDF publication then GREEN verified non-publication after counter gate. No real account/sign-in or Cloudflare mutation.
