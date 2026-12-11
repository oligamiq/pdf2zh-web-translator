# PDFTR verified backend source parity recovery (2026-12-11)

This source change restores patches that the current production PC API already
runs, but were missing in GitHub main. This is a source backport, **not** an
instruction to deploy the GitHub candidate to the pinned running host.

## Provenance

The nine Japanese runtime files (four `.py` modules and five language data
files) were recovered from verified 2026-12-01 release commit `883eb70`
(`release/pdftr-ja-public14-fix2-20261201`). Every SHA-256 hash matches
`v2-pc-api-1:/app/` on 2026-12-11. The matching vendor
`patch_siliconflowfree.py` adds a Japanese target and bounded retranslation
before caching free-provider mixed-language fragments.

The patched *native* BabelDOC Rust library currently deployed does **not**
match the older December 1 Rust patch. It matches the 2026-12-03
`pdftr-pc-api:ligature-geometry-20261203-candidate` image, sourced from
commit `50c05cf`:

- `babeldoc-0.7.1-inline-image-math.patch`: SHA-256
  `2374f5d9d48154e0e90deb88d61c9d2694813b31a1c4f433f5642f3400fb9d76`.
- `babeldoc-0.7.1-prose-ligature-bbox.patch`: SHA-256
  `4f88750b91023fb0dff079141da6837c3c43c952238315af5531c809b24764f3`.
- BabelDOC *Python* CMap normalization and reviewed glossary precedence were
  preserved from the first two file hunks of the 2026-12-01 Rust patch, now
  separately pinned as `babeldoc-0.7.1-japanese-cmap-glossary.patch`: SHA-256
  `870d2ae68b33c43ebbe5b73e4d5fe7d0cce579b0ad4991c2b9d39eb016c9d1db`.

The pinned Dockerfile verifies all hashes and applies the patches in that
order after verifying the pinned upstream BabelDOC source commit. Never apply
the complete December 1 Rust patch together with the December 3 replacement.
Doing so would reintroduce conflicts or silently change native behavior.

## Fail-closed behavior and validation

The recovered agent rejects previously BabelDOC-translated input *before*
provider selection. For English-to-Japanese WPT sources it supplies the
reviewed terminology CSV, and it validates the output monolingual Japanese
PDF and auto-glossary *before* reporting success. Simplified Chinese script,
incorrect scientific terms, and CJK compatibility Unicode are rejected;
mathematical glyphs and source text are not silently rewritten. Provider 503
and 99% retry/defer logic remains sourced from the current merged main.

The added unit/integration tests cover these guards plus missing patch files,
checksums and Dockerfile application. Full Python backend tests use a
network-isolated test container and synthetic HTTP mocks. A source-level green
test is **not** proof of native Rust rebuild parity, full-scale PDF layout
correctness, or real Gemini output; those are separate release gates.

## Deployment guard

Keep the existing Docker PC and namespace-sharing sidecar pinned. Before any
future cutover, inspect and compare native `babeldoc/_rust_il.abi3.so`,
`pdf_creater.py`, `translation_config.py`, the installed SiliconFlowFree
translator, Python modules, and language data; verify Docker cold-start,
public semantic health, zero active D1 jobs, and paired rollback. See
`docs/operations/pinned-production-release-policy.md`. Do not repoint the
protected DSH Gateway canary or retry actual Gemini while the upstream 503 is
unchanged.
