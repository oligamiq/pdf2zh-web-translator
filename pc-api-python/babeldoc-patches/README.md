## 2026-12-11: current verified production patch composition

Current image rebuild uses the 2026-12-03 native Rust inline/math patch SHA 2374f5d9... and ligature patch SHA 4f88750..., **not** the older 2026-12-01 Rust patch. The 2026-12-01 Japanese Python CMap normalization and glossary precedence are reapplied by the extracted standalone `babeldoc-0.7.1-japanese-cmap-glossary.patch` (full SHA-256 pinned in Dockerfile). The vendored pdf2zh-next Japanese language guard is applied separately by `vendor_patches/patch_siliconflowfree.py`. These combinations are the audited source reconstruction of current 2026-12-11 live Python + Rust artifacts; only a completed build and runtime parity validation prove equivalence.

The historical notes below describe the older Dec 1 release; do not treat its single large Rust patch as the latest production build input.

# PDFTR inline-image math layout patch (BabelDOC 0.7.1)

This patch fixes the specific defect where PDF image XObjects used as mathematical
glyphs remain at source coordinates while translated text is reflowed.

## Source and legal notices

- Upstream: [BabelDOC](https://github.com/funstory-ai/BabelDOC), AGPL-3.0
- Exact upstream commit: `d922e2b0c5a353bde8731921eb442c07ae75849d` (v0.7.1)
- Local patch: `babeldoc-0.7.1-inline-image-math.patch`
- Patch SHA-256: `d86d98ce868f128231d96c7d2ea334444ed4f04c13b2bb2f2747e969499d125e`
- Developer source branch: `investigate/pdftr-inline-image-anchors-20261128`
- Pinned implementation commit: `7992cac02ea5ec68b22ead7d82c2ac102c73bfd2`

Both the default `pc-api-python/Dockerfile` **in this patch branch** and the
explicit `Dockerfile.inline-math` download pinned upstream source, check its
commit, verify the patch SHA-256, apply the patch, and build the native extension
against Debian Bookworm. The original production checkout and running service
are not changed by constructing this candidate.

The upstream AGPL-3.0 license applies to this derivative BabelDOC code. Preserve
and comply with applicable license and source-offer obligations when distributing
or offering the modified backend over a network.

## What the patch changes

1. Identify small image glyphs in source text-line gaps without attaching
   ordinary letters, large figures, or unrelated display equations.
2. Create paragraph-owned `PdfFormula` units containing the image XObjects, so
   the translated text and its mathematical symbols are placed together.
3. Support formula geometry and typesetting/relocation when no PDF text glyphs
   are present.
4. Leave image resources, xrefs, and unclaimed figure objects intact.
5. Associate thin vector overbars with image-glyph formula runs before paragraph reflow.
   Source square-root vincula are `PdfCurve` objects, not `PdfForm` images; the
   previous image-only patch left these lines at their old coordinates and caused
   them to disappear under reflow whiteouts. The corrected patch moves both
   representations in a single mathematical formula unit.
6. Conservatively reject unrelated long rules, distant vectors, and thick boxes
   when assigning vector paths to inline image groups.


The original PDFTR project pins `babeldoc==0.7.1`. Do not upgrade to another
BabelDOC version by silently reusing this patch.

## Build the isolated candidate

From the repository root:

```bash
docker build --file pc-api-python/Dockerfile.inline-math \
  --tag pdftr-pc-api:inline-math-local ./pc-api-python
docker run --rm --network none --entrypoint python \
  pdftr-pc-api:inline-math-local \
  -c 'from babeldoc import _rust_il; print(_rust_il.__file__)'
```

Do not change the running Compose deployment or Watchtower target to this image
without separate release authorization, rollback and rendered-document tests.

## Real-document regression checks

The public paper `Distributed Parametric Resonator: A Passive CMOS Frequency
Divider` contains numerous image-based math glyphs. A source PDF and its
experimental output (same page order, page count, and XObject IDs) can be
compared with:

```bash
python pc-api-python/tests/verify_babeldoc_inline_math_pdf.py \
  original_selected_2_3_5.pdf translated_selected_2_3_5.pdf \
  --min-moved 20 --min-japanese 20
```

Verified in an isolated Python 3.11 BabelDOC0.7.1 environment on 2026-11-28,
using offline synthetic Japanese reflow (not a real translator API call):
page 2: 684 image instances preserved, 137 moved; page 3: 133 preserved,
81 moved; page 5: 343 preserved, 83 moved. No images lost.

This regression does **not** establish semantic translation quality or every
paragraph's collision-free layout. Check rendered images on affected documents
before a production release.

## Test through the actual pdf2zh-next native translation subprocess

The isolated offline smoke fixture checks both ordinary and JSON-batch OpenAI
compatible prompt contracts. Importantly, the model prompt contains example
placeholders that are **not** part of the translated document: an incorrect
mock of this contract can silently generate extra formula glyphs. The protocol
regression tests explicitly reject this behavior.

Prepare a private test directory with the public, unmodified source PDF named
`source-page-2.pdf` and the necessary BabelDOC models/fonts under
`.cache/babeldoc`. Do not commit customer PDFs, cache files, credentials,
or the generated PDF files. In a shell at the project root:

```sh
python3 -m unittest discover -s pc-api-python/tests \
  -p 'test_inline_math_mock_protocol.py' -v
docker build -f pc-api-python/Dockerfile \
  -t pdftr-pc-api:inline-math-candidate ./pc-api-python
docker run --rm --network none --cpus 2 --memory 4g \
  -v "$PWD/pc-api-python/tests/fixtures:/fixture:ro" \
  -v "/path/to/private/test-workdir:/work:rw" \
  -e HOME=/work -e XDG_CACHE_HOME=/work/.cache \
  -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 \
  --entrypoint /bin/sh pdftr-pc-api:inline-math-candidate \
  /fixture/run_native_mock.sh
python3 pc-api-python/tests/verify_babeldoc_inline_math_pdf.py \
  /path/to/private/test-workdir/source-page-2.pdf \
  /path/to/private/test-workdir/out-pdf2zh-mock/source-page-2.no_watermark.ja.mono.pdf \
  --min-moved 100 --min-japanese 20
```

The mock responds only on loopback inside `--network none`, returns proper
JSON array records for native LLM-only batches and ordinary text for small
translation probes, and keeps original math placeholders intact. No external
AI model or API key is required. The test deliberately inserts Japanese
characters without performing a semantically accurate translation.

Observed on the public paper's source page 2 in Debian Bookworm with
pdf2zh-next 2.10.2 on 2026-11-29: seven mock HTTP requests, native child
completed and exited, two PDFs generated; 684 image instances before and
after, 663 small math-size images before and after, 137 images moved with
text, no extra/duplicate image instances. The bilingual PDF is a side-by-side
layout and should be assessed separately from the mono PDF.

This test establishes the native translation call path and math placement
but not real Gemini fidelity or a safe production deployment.

## Radical-overbar PDF regression

The same public paper's second page has an 18.42 pt x 0.42 pt overbar
above the image glyphs in `omega * sqrt(L C_0)`. The original implementation
produced 32 rather than 33 drawing paths: that overbar was lost.

Run this optional PyMuPDF-based regression against the original page-2 PDF
and a newly translated page-2 PDF:

```bash
python pc-api-python/tests/verify_babeldoc_radical_overbar_pdf.py \
  source-page-2.pdf translated-page-2.ja.mono.pdf
```

The test locates the source radical glyph, determines its actual reflow scaling,
predicts the overbar position and checks the relocated vector path. It fails
against the original translated output and passes on the corrected engine.
This is a rendering/regression gate only; the Japanese text in the offline
reflow fixture is synthetic and does not certify model translation quality.

Offline verification 2026-11-29: Rust helper tests 7/7; Rust cargo check PASS;
native Rust extension rebuilt PASS; old PDF regression RED; corrected page 2
PDF regression GREEN; 33/33 vector paths preserved; 684/684 image placements
preserved (663/663 small glyphs; 137 moved), Japanese character count 265.


## Japanese target-language and glossary quality protection (2026-11-29)

**Verified failure**: the identical 11-page source PDF yielded a correct Japanese
glossary on November 28, but on November 29 an automatic retry on the native
`SiliconFlowFree` fallback generated Simplified Chinese technical terms
(`signal propagation constant -> 信号传播常数`,
`capacitance -> 电容`) and mixed them into the Japanese output.

The fix has three independent safeguards:

1. In the pinned BabelDOC Rust term extractor, use an explicit Japanese
   target language rather than the opaque `ja` code, replace the formerly
   language-independent Simplified Chinese glossary example with an idiomatic
   Japanese example, and avoid language-biased examples for other locales.
2. The pinned pdf2zh-next `2.10.2` SiliconFlowFree translator's Python source
   has a SHA-256-guarded, reproducible patch in
   `vendor_patches/patch_siliconflowfree.py` that maps `ja` to explicit
   `Japanese (日本語 ... NOT Simplified Chinese)`. That changes the upstream
   translator cache key, isolating existing potentially polluted translations.
   Only the native SiliconFlowFree translator receives this override.
3. `translation_language_quality.validate_translation_language` runs AFTER
   the translator subprocess has exited but BEFORE the PC agent reports job
   success. It checks both the Japanese monolingual PDF's extracted text and
   the auto-generated glossary target column for simplified-Chinese-only
   glyphs and high-confidence Chinese technical phrases not present in the
   source. On mismatch, the provider attempt fails with a Japanese explanation
   and the normal fallback may continue. No machine guess or global text
   replacement is performed; no malformed Japanese PDF is reported as success.
   The legacy manual-run path also checks output.

The tests contain a RED/GREEN agent control-flow regression, deterministic
language samples, and the actual prior Chinese and earlier Japanese PDF
outputs on the offline host. Only page images/term content from local
fixture files are used; third-party model API calls are not needed.
This quality gate is deliberately conservative, not a universal Japanese
grammar checker. A translation can still have ordinary mistranslations even
when it passes the glyph screen. A new valid translation must be generated
by a provider for previously failed/mixed-language jobs; the old outputs are
not retrospectively fixed.

Development source commit: `7992cac02ea5ec68b22ead7d82c2ac102c73bfd2`.
The original production checkout and running Compose service are unchanged
until a separately authorized, rollback-protected cutover.


## 2026-11-30: Actual vector radical regression and script QA

In a real SiliconFlowFree Japanese translation of the reference paper page 2,
the source radical image (xref279) moved but its thin vector overbar vanished
(32 output drawings versus 33 source). The old numerical/image-only QA did
not detect this. A config A/B test proved the usual non-formula-line cleanup
was deleting that vector rule before the source-image formula anchoring stage.
Disabling cleanup globally fixed the bar but is NOT the release solution.

The pinned source fix `b5881f8a0ccbb7c80f2da0d8cbcf30aba08d0ea6`
preserves the original processing stage order (reordering prematurely caused
the `min() iterable argument is empty` exception) and uses the *same* strict
formula glyph/curve matcher to shield ONLY related vector rules from normal
line cleanup. The line cleanup continues for other objects. The independent
`verify_babeldoc_radical_overbar_pdf.py` checks the *actual* xref279 moved
image and its vector bar geometry with tolerance; it is now mandatory at the
end of `tests/fixtures/run_native_mock.sh`. The OLD candidate failed,
the new source with normal line cleanup ON passed (33/33 drawings).

The real free provider also sometimes emitted `2次谐波生成` despite the
Japanese prompt. The SiliconFlowFree vendor source patch now checks each
new response for newly introduced Simplified-only glyphs, safely retrying
at most twice with explicit Japanese scientific terminology and preserved
placeholder constraints; after exhaustion it refuses the contaminated
response rather than caching it. Chinese quotations present in the input
are not silently changed. The added versioned cache key avoids reusing
previously accepted mixed-language outputs. Whole-paper end-to-end with the
new candidate still requires fresh verification and is NOT the same as
production deployment.


### Standalone page-3 radical: second independent bar failure (2026-11-30)
Another source-page radical (full paper page3) uses root image glyph xref279
at approximately (50.24, 542.34) with thin overbar (57.90, 542.40) to
(69.90, 542.82), but its glyph group is *not* text-line anchored and does
not reflow. The previous PDF output retained the images but dropped this
vector (source page3 had 4 drawings, result had 3). The first image-anchored
bar fix protects page2, not this separate standalone case. A new narrowly
gated image-glyph coverage matcher now protects small horizontal vector bars
that are >=70% supported by two or more tiny colocated image glyphs, without
requiring a native text anchor; it rejects unrelated long table rules, large
figures, or single-glyph false positives. Rust RED before helper creation,
GREEN 9/9 pure matcher tests, source commit
`9766bd2f4abf683ae291692fc567a0b9156cde45`. The
`verify_fullpaper_acceptance.py` isolated QA additionally checks this
standalone page3 bar while leaving ordinary non-formula line cleanup ON.
No live production deployment occurred.


### 2026-11-30: Source-glyph ownership timing for standalone bars

The standalone page3 bar fixture initially still failed (input 4 vector drawings,
output 3), despite the geometry-only guard tests passing. The reason is that
`assign_elements` may move source image PdfForms to nested formula ownership
*before* `remove_lines` inspects page forms, so it loses the original evidence
of the bar's supporting glyphs. The source implementation now snapshots the
page-owned image glyph bounding boxes immediately BEFORE formula assignment,
then passes that immutable snapshot to the standalone curve matcher used by
line cleanup. No formula stage is globally reordered and ordinary deletion
remains enabled. The glyph geometry snapshot fix is source commit
`6966a97eb70818a1e9e360f0a730925c5cee3142`.
Actual one-page page3 host reflow evidence is required before release.


### 2026-11-30: Correct PDF bottom-up bar-vs-glyph geometry

The image glyph forms were indeed snapshotted (133 originals) but the
standalone page3 bar was still deleted in a native test. The first proximity
matcher had been derived from PyMuPDF's top-down page-space Y coordinates,
whereas BabelDOC's intermediate-layout Y coordinate is bottom-up. A
source-derived bottom-up real-geometry unit regression (raster-space page
height 792pt) was added; it failed before correction and passes after
allowing conservative 6pt vertical proximity on both sides of small image
glyph bounds. The overlap-coverage >=70%, >=2 small glyphs, rule width <=90pt
and exclusion tests stay in place. This is source commit
`280248c68ba0215958885f4fc89857c244f85660`.
Full native page3 reflow with normal cleanup ON must pass before release;
passing pure geometry tests is insufficient evidence.

### 2026-12-01: public 14-page English-to-Japanese CPT regression

Actual public job 5760635a-d5b6-4032-87a8-5c112b14be6a on 14-page
English CPT paper revealed two inline radical overbars left behind on
page 12, 380 CJK compatibility ideographs in copied Japanese text, and
incorrect automatically extracted electrical-engineering terminology.

The native BabelDOC patch now binds zero-height stroked overbars to
their one-character sqrt PdfFormula based on original bottom-up geometry.
Matching is limited to a narrowly adjacent horizontal line starting
at the root glyph's right edge, width<=90pt and height<=0.8pt.
The page-12 native stage-capture experiment moved BOTH overbars and
left two unrelated page-level vectors in place. This closes a case
missed by the earlier image-PdfForm-only rule.
The BabelDOC Python subset-font mapping fix strips the six-letter
prefix from a PDF embedded font before matching the canonical font
name. Its existing ToUnicode canonicalization removes compatibility
aliases while preserving identical raster pixels. Actual 14-page
translated PDF had 380 compatibility ideographs; patched mapping
removed all 380 with identical rendered page1 bytes.
Auto glossary extraction previously hid user supplied reviewed terms
when automatic extraction was enabled. Native Rust and Python now
retain reviewed terms first and filter conflicting auto terms from
the prompt and from the exported automatic glossary. PDFTR injects
a curated English-Japanese WPT glossary only for recognized English
WPT input papers. Output publication checks raw compat glyphs before
NFKC and known unmistakably wrong domain translations.
No changes to the already-produced user job files or production.

Evidence:
- native source commit 86ded5bdde9c3405f102231b066a698742cd2c96
- QA files /mnt/hdd/pdftr-ja-quality-qa-20261129/real-14page-stage-20261130/
- real job original/results preserved in /mnt/hdd/pdf2zh-web/data/
- Rust 12/12 geometry and 1/1 glossary integrated tests passed
- full product suite 88/88 passed with candidate source overlays
- require built-image and real-model revalidation before production.

## Footnote layout overlap and ghost English fragments (2026-12-11)

The IEEE metal-barrier WPT paper (DOI 10.1109/TIE.2018.2849991,
private 11-page source, page 1) exposed a different defect from the
December 3 Latin-ligature formula-classification regression. The native
production-image debug IR proved that the text was intact at `create_il`,
but `layout_generator` produced two overlapping regions:

- `plain text` id16, x36..291 and y102..131;
- `fallback_line` id121, x46.2..288.6 and y94.6..102.7.

The default region priority selected the higher-ranked `plain text`
for 14 glyphs that overlapped it by only 1.9–8.9% while the true
`fallback_line` contained 100% of each glyph. `paragraph_finder`
therefore split a single English footnote line into 21 alternating
segments; later model requests were fragmented and the Japanese PDF
retained English characters. No glyphs were formulas in this case.

The additive, SHA-256-pinned
`babeldoc-0.7.1-grazing-fallback-layout.patch` is applied **after**
the existing inline-image math, Latin ligature, and Japanese CMap/glossary
patches. It changes only the **default** layout selection when the
winning `plain text` has <10% glyph coverage and a `fallback_line`
covers >=90%, with a guard preserving substantial formula, figure,
image and table ownership. User-provided explicit priorities are never
overridden. The existing math/ligature/CMap patch files are unchanged.

Regression evidence in a separate private test workspace:
- Real original source text intact; actual Japanese mono and bilingual
  output both fail English-fragment assertions before the fix (RED).
- Rust targeted `pdftr_fallback_line_boundary.rs` ran RED (2 intentional
  failures/7), then GREEN (7/7).
- Existing `pdftr_image_formula_bounds.rs` 3/3 GREEN.
- The read-only real-page layout policy simulation predicts exactly 14
  owner changes out of 5,416 source glyphs, none outside that footnote.
  This simulation is not a substitute for a newly translated PDF.
- `test_release_image_parity_contract.py` fails when the new patch is
  missing and passes after Dockerfile integration; all prior patch
  hashes remain pinned.

Do not commit the privately provided IEEE PDF, requeue the historical
user job, or deploy this fix before the new image has passed the real
PDF native/visual regressions, protected quality checks and the host
paired-sidecar safety gates.
