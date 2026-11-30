# PDFTR Japanese scientific PDF public E2E — December 2026

The selected 14-page original English CPT research PDF matches the actual
public translated job 5760635a-d5b6-4032-87a8-5c112b14be6a.
User upload, backend success, and mono download HTTP200 are verified;
this does NOT imply that PDF contents met the intended visual/semantic
quality.

## Three concrete failures and source-level repairs

1. Page12 two inline stroked sqrt root signs had their horizontal
   vector lines left at original page coordinates after translation.
   Original root-to-rule alignment 2/2, translated 0/2. Native
   page12 isolated reflow with fixed source: 2/2, using two owned
   PdfCurve objects in the two PdfFormula nodes. Page-global curves
   went from 4 to 2; unrelated page vector strokes unchanged.
2. Font mapping skipped six-letter subset-prefixed embedded Japanese
   fonts. The translated PDF contains 380 new CJK Compatibility
   Ideographs, source none, prior separate 11page benchmark 393.
   Fix name matching at ToUnicode CMap repair. Actual PDF after
   CMap repair: zero compatibility ideographs, exact same page1
   raster bytes. Fail closed before release if new compatibility
   aliases appear.
3. English electrical terms auto-extracted incorrectly, e.g.
   admittance to 導入率 (must be アドミタンス); conjugate-image
   solution to 共役画像解. Reviewed English-Japanese technical
   glossary is loaded for en-ja WPT inputs. Rust and Python honor
   reviewed glossary even when auto extraction is enabled, filtering
   conflicting automatically extracted suggestions. Final gate
   rejects known incorrect terminology, not merely Chinese glyphs.

## Evidence and limits

Original immutable public job input, produced mono/dual PDFs and
glossary preserved under /mnt/hdd/pdf2zh-web/data/
QA screenshots and diagnostics are under
/mnt/hdd/pdftr-ja-quality-qa-20261129/drive-test-papers/
real-public-job-5760635a-visual/
Native stage capture under
/mnt/hdd/pdftr-ja-quality-qa-20261129/real-14page-stage-20261130/
Native source commit 86ded5bdde9c3405f102231b066a698742cd2c96.
Rust 12 geometry tests, Rust reviewed-glossary test and full Python
suite 88 tests passed. Semantic correctness cannot be guaranteed
for every technical expression; do not silently rewrite the final PDF.
Before release, build the product candidate from the pinned BabelDOC
patch and run both old and new real-PDF geometry checks, full generated
14-page Japanese text/glossary quality, and rollback preflight.
This source evidence does not mean production was redeployed.
