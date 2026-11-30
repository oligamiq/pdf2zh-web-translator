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

## Task 3 — Real SIWC authentication and PDFTR pipeline (not in this preparation slice)

- [ ] Integrate official @siwc/local with actual local browser OAuth and protected credentials.
- [ ] Run model listing and a single explicitly authorized test inference; measure ChatGPT usage.
- [ ] Define user-owned local/VM PDF pipeline interface; reject public multiuser token proxy.
- [ ] Integrate with BabelDOC translation entrypoint; preserve Japanese and math postconditions.
- [ ] UI/usage limits, disconnect, reauthorization, cache hit telemetry and end-to-end comparison.

**Release gate:** all Task 3 checks plus separate deployment authorization; this branch is not production.
