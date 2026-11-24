# PDFTR genuine PDF pipeline, fake API: 2- and 10-page cache/partial-failure evidence

Date: 2026-11-24 JST. Scope: investigation following user request `Continue`, resuming the staged Gemini 3.1 Flash-Lite PDFTR cutover.

## Safety and test boundary

- Executed the **actual `pdf2zh-next==2.10.2`** Python high-level translation engine and BabelDOC layout-to-PDF pipeline, in a clean Python 3.12 environment managed by Rust uv under `/tmp/pdftr-e2e-venv-20261124`. System Python is 3.14 and incompatible with `pdf2zh-next 2.10.2`; no system package, Docker/Nix environment, production service, paid API, Google credential or production D1 modification.
- The OpenAI-compatible API backend was a **127.0.0.1-only mock server**, returning deterministic mostly-pass-through Japanese-marked text, not a real LLM. No statements about accurate Japanese scientific translation or real Google 3.1 API reliability can be drawn from these results.
- Generated exclusively **synthetic** academic-style pages via `scripts/generate_pdftr_synthetic_paper.py` (no user content), with synthetic MR-WPT paragraphs, 13.56 MHz, η/k/E/V, tables and equations; 10-page input was 67,289 bytes. The real text extraction and layout processing was exercised, including PDF creation, but figures/fonts/layout fidelity was not graded by human.
- `scripts/test_pdftr_synthetic_e2e.py` is a reproducible isolated mock harness. It verifies the PDF title and author to **reject unrelated/user PDFs** before logging sample prompts. Its HTTP request counters record actual provider-facing requests from the engine; **not** Google usage or provider-token billing.

## Measured successful repeated runs

| Input and run | Provider-facing mock HTTP requests | Wall seconds | Outputs |
|---|---:|---:|---|
| 2-page, first, fresh cache | 47 | 71.2 | Valid 2p mono and 2p dual PDF |
| 2-page, separate Python process same HOME/cache | 2 | 11.06 | Valid 2p mono and 2p dual PDF |
| 10-page, first, fresh cache | 137 | 69.25 | Valid 10p mono and 10p dual PDF |
| 10-page, separate Python process same HOME/cache | 2 | 33.19 | Valid 10p mono and 10p dual PDF |

- 2-page SQLite `pdf2zh_next/cache.v1.db`: 35 cached translation rows; 10-page: 92 rows. On the **first** 10-page run, engine itself reported 260 internal translation calls, 124 cache hits, because the synthetic paragraphs deliberately repeat. The 137 mock HTTP requests also include preflight short `Hello` prompts. These results are **not a general per-10-page API budget** for unique real papers: previous planning estimate 100–200 calls/10p must be checked against realistic data.
- Timing comparisons between the initial 2-page run (qps/pool=2) and 10-page run (qps/pool=4) should not be interpreted as normalized throughput. Both ran on the same isolated host, but settings differ.
- The persisted cache at `Path.home() / '.cache/pdf2zh_next/cache.v1.db'` stores plaintext `original_text` and `translation` in SQLite, keyed by translator name + language/model/prompt settings + source text. Cache lookup is stable across independent Python processes with the same HOME.
- Existing Docker Compose **mounts only `${HDD_BASE}/data:/data`**, not the container's root HOME cache; container recreation currently does not promise retention. Do **not** naively mount a single global plaintext cache without a per-job/user privacy and expiration plan. User-visible guest retention is 24h.
- Staged PC agent model value now uses `route-` + first 14 hex chars of SHA256(job ID) as the pdf2zh cache model key. The local router replaces request `model` with the real provider model before forwarding, so cached translations stay isolated **between job IDs** while deterministic within a given job across reruns. This does not yet address on-disk privacy/purge or container replacement.

## Interrupted/fault-injected real PDF engine test

Two-page input, first run of fresh mock instance responds HTTP400 to all requests **after the first 18**, with success otherwise; errors are sent solely by synthetic localhost mock:

| Run | API requests | Backend process result | Japanese-marked phrase count in mono PDF | Extracted text bytes |
|---|---:|---|---:|---:|
| First (many injected HTTP400 responses) | 49 | **exit 0**, still emitted `finish`, still wrote PDF | **9** | 14,557 |
| Second (mock errors removed, same cache) | 32 | success PDF | 29 | 37,596 |
| Third (same cache) | 2 | success PDF | 29 | 37,596 |
| Separate clean comparison | 47 | success PDF | 29 | 37,596 |

**Critical discovery**: BabelDOC/pdf2zh-next can produce `finish` and valid PDF structure while translation segments silently fail, leading to **incomplete Japanese output**. Never mark job completed purely because generator returned or even emitted `finish`. The staged PC agent now refuses to mark the **Gemini attempt** successful with any recorded gateway segment failure, even when later segments succeed and `finish` arrives. It also rejects engines that exit without any `finish` event and suppresses premature 100%/`completed` progress on known segment errors. **Legacy non-quota alternate-provider fallback still exists** and could subsequently complete the overall job; the user's conditional no-fallback policy depends on future real Gemini stability proof. Mocked agent-loop tests were observed failing RED before implementation and passing GREEN afterward. These protections are not yet production-deployed.

## Quota and privacy release constraints discovered

- Guest/public jobs use `public_expires_at` set to **creation+24h**; weekly shared Free quota can reset later than that. Prior defer implementation incorrectly accepted a retry beyond job expiry. Stage Worker now refuses a defer whose due timestamp is not before public expiration (HTTP409; no false promise), proven RED 200 then GREEN 409 with a SQLite-backed integration test. **Guest auto-resume beyond the 24h retention window is NOT solved**, and no private input retention time was extended.
- A concurrent request success previously cleared a quota marker from another request, creating false completion/rate hammer. Stage PC router retains Gemini429 marker through subsequent completions and refuses later new requests in that same job attempt. TDD RED/GREEN tests cover both races.
- Stage cache model key is job-scoped; untranslated segments are not cross-cached into a separate user's job. This **does not** make the plaintext cache compliant with guest 24-hour retention until deletion/purging is designed and verified.
- Existing provider-specific rate quotas (RPM/TPM/RPD) from user's exact Google AI Studio project are unverified; staged code uses the one verified model `gemini-3.1-flash-lite`; actual Google Gemini scientific PDF success/quality and long-run availability remain untested.
- Ten-account/project pool postponed by user, as is final user review of weekly shared Free numeric cap, provider data-use disclosure and production cutover.
- New DB migration `0018_quota_deferred_jobs.sql` remains **PENDING** on production D1. Do not deploy Worker/agent until it is reviewed and applied in order at release.

## How to reproduce mock E2E in an already authorized isolated environment

1. Ensure Python 3.12 has `pdf2zh-next==2.10.2` and system Python has ReportLab + `pdfinfo` / `pdftotext` installed (per existing policies). No dependency installation is necessary for existing environments already provisioned.
2. Generate 10-page synthetic PDF:
   `python3 scripts/generate_pdftr_synthetic_paper.py --pages 10 --output /tmp/pdftr-qa-10pages.pdf`
3. Run mock engine with an isolated HOME and only a temporary localhost port:
   `PDFTR_MOCK_TEST_PDF=/tmp/pdftr-qa-10pages.pdf PDFTR_MOCK_TEST_ROOT=/tmp/pdftr-qa-10pages-run PDFTR_MOCK_TEST_PYTHON=/path/to/isolated/py312/bin/python PDFTR_MOCK_TEST_RUNS=2 /path/to/isolated/py312/bin/python scripts/test_pdftr_synthetic_e2e.py`
4. Review `summary.json`, individual `runN.log`, `pdfinfo` and `pdftotext`. Never pass a user's PDF; harness rejects documents without the exact synthetic title+author marker.

Raw **durable Git evidence** is in `docs/experiments/evidence/20261124-pdftr-synthetic-e2e/`: three exact mock `summary.json` copies, three orchestrator logs, and `output-pdf-validation.json` with hashes, page counts, text sizes and known synthetic Japanese test marker counts. The following additional temporary paths held the full test outputs: `/tmp/pdftr-e2e-smoke-20261124/summary.json`, `/tmp/pdftr-e2e-10page-20261124/summary.json`, `/tmp/pdftr-e2e-interrupt-2page-20261124/summary.json`, and corresponding orchestrator logs `/tmp/pdftr-e2e-*-orchestrator-20261124.log`.

## Remaining work / no false completion claim

1. Run a **bounded real Gemini 3.1 Free API** representative PDF integration once exact project Free request quotas and no-paid property are actually verified. Short-text 3/3 provider successes in previous checkpoint are not a production acceptance proof.
2. Design per-job encrypted or automatically purged cache storage if wanting to survive container recreation; reconcile guest 24h retention and weekly quota pause **without retaining guest content beyond agreed scope**.
3. Verify complete translation fidelity (equation placeholders, tables, text extraction, Japanese readability), output error states, retries/429 and service recovery with a real provider.
4. Determine conservative shared Free weekly cap and privacy notice based on **real measured model limits**; obtain user's final approval then plan canary, D1 0018 migration and rollback. No production rollout performed in this session.
