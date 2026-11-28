# PDFTR inline-image math layout patch (BabelDOC 0.7.1)

This patch fixes the specific defect where PDF image XObjects used as mathematical
glyphs remain at source coordinates while translated text is reflowed.

## Source and legal notices

- Upstream: [BabelDOC](https://github.com/funstory-ai/BabelDOC), AGPL-3.0
- Exact upstream commit: `d922e2b0c5a353bde8731921eb442c07ae75849d` (v0.7.1)
- Local patch: `babeldoc-0.7.1-inline-image-math.patch`
- Patch SHA-256: `2374f5d9d48154e0e90deb88d61c9d2694813b31a1c4f433f5642f3400fb9d76`
- Developer source branch: `investigate/pdftr-inline-image-anchors-20261128`
- Pinned implementation commit: `6c1e95398c6061bcc808d306107cb18a492d8038`

The staged Dockerfile downloads the pinned upstream source, checks its commit,
verifies the patch hash, applies the patch, and builds a native extension against
Debian Bookworm. The existing production Dockerfile remains unchanged.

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
