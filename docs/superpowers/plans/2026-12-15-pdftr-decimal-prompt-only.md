# PDFTR Decimal Literal Prompt-Only Trial Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:test-driven-development, superpowers:verification-before-completion. This scope deliberately excludes any numeric masking, restoration, response-validation, global punctuation replacement, translation-model migration, or Rust/relay changes.

**Goal:** Strengthen English-to-Japanese scientific translation instructions so that decimal points (3.56, 1.26) and scientific notation are reproduced faithfully without any new postprocessing.
**Architecture:** Use the existing pdf2zh-next translation.custom_system_prompt option for manual and agent translation SettingsModel construction, preserving existing prompts and all other settings. Keep implementation isolated from the source checkout's unrelated dirty changes.
**Tech Stack:** Python 3.11 production runtime, Python standard-library unittest, pinned BabelDOC Rust already deployed.
**Spec:** User selected option 3 only on 2026-12-15; existing PDFTR decimal issue in ChatGPT_Context, with confirmed 3.56->3(U+3002)56 in user PDF page 5.

## Global Constraints
- Baseline exact origin/main = 5a6f215fe29865c9c336c2e7eb942b6aab6c6c57; existing production PC immutable image e660ac05b699.
- Original checkout has preexisting unrelated dirty changes. Only isolated HDD worktree may be edited.
- Root filesystem was 100% full. Keep test artifacts on HDD, do not expand Docker root.
- Production text correctness cannot be guaranteed by prompt alone. No "bug fixed" claims without real Gemini PDF evidence.
- Do not modify numeric parser, formula/layout/CMap, engine request routing, Worker or response body.
- Prior stable release is rollback point. Do not deploy unless full safeguards/verification are available.

## Task 1: Prompt and settings wiring
**Files:** Create pc-api-python/numeric_translation_prompt.py; modify pc-api-python/main.py; create pc-api-python/tests/test_numeric_translation_prompt.py.
**Interface:** with_numeric_fidelity_prompt(translation_config: dict) -> dict, returning copy, selectively adding custom_system_prompt for Japanese.
- [ ] Write unit tests for Japanese role and exact sample decimals/scientific notation, non-Japanese unchanged, custom prompt preservation, non-mutating input, both SettingsModel call paths.
- [ ] Run tests and confirm expected failure (red).
- [ ] Add only prompt helper and wire two existing SettingsModel calls.
- [ ] Run tests (green) and full applicable PC tests.
- [ ] Verify live pinned runtime supports the field and native ordinary/LLM-only both honor it.
- [ ] Verify exact diff touches only prompt helper, test, two config calls, and this plan.
- [ ] Commit branch with scoped paths.

## Task 2: Safe release gate
- [ ] Evaluate isolated image build path, disk/IO and rollback feasibility.
- [ ] Validate real synthetic actual-model PDF output before saying production behavior changed.
- [ ] If blocked, leave prod unchanged and state exact gap, not success.
