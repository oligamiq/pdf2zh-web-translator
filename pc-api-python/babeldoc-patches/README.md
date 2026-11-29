# PDFTR inline-image math layout patch (BabelDOC 0.7.1)

This patch fixes the specific defect where PDF image XObjects used as mathematical
glyphs remain at source coordinates while translated text is reflowed.

## Source and legal notices

- Upstream: [BabelDOC](https://github.com/funstory-ai/BabelDOC), AGPL-3.0
- Exact upstream commit: `d922e2b0c5a353bde8731921eb442c07ae75849d` (v0.7.1)
- Local patch: `babeldoc-0.7.1-inline-image-math.patch`
- Patch SHA-256: `ec5ae582c7ae430e21a87ca29f0ad616b9d9c315f6498e744a5435b7c49d2132`
- Developer source branch: `investigate/pdftr-inline-image-anchors-20261128`
- Pinned implementation commit: `a0054e94e5e68b9fe3d01b03a212c7c5ae3454e7`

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
