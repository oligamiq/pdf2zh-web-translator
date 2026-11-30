"""CJK compatibility aliases must not leak through BabelDOC's subset-font ToUnicode."""
import os
from pathlib import Path
import tempfile
import unittest

import pymupdf
from babeldoc.format.pdf.document_il.backend.pdf_creater import reproduce_cmap


def count_compatibility_ideographs(pdf):
    return sum(
        0xF900 <= ord(ch) <= 0xFAFF or 0x2F800 <= ord(ch) <= 0x2FA1F
        for page in pdf
        for ch in page.get_text()
    )


class SubsetFontToUnicodeTests(unittest.TestCase):
    def test_real_japanese_result_normalizes_compatibility_aliases_without_redrawing(self):
        source = os.environ.get("PDFTR_14PAGE_TRANSLATED_PDF")
        if not source:
            self.skipTest("Set PDFTR_14PAGE_TRANSLATED_PDF to immutable QA fixture")
        with pymupdf.open(source) as original:
            self.assertEqual(len(original), 14)
            self.assertGreater(count_compatibility_ideographs(original), 300)
            expected_pixels = original[0].get_pixmap(alpha=False).samples
            reproduce_cmap(original)
            with tempfile.TemporaryDirectory() as tmp:
                patched = Path(tmp) / "updated.pdf"
                original.save(str(patched))
                with pymupdf.open(str(patched)) as actual:
                    self.assertEqual(count_compatibility_ideographs(actual), 0)
                    self.assertEqual(actual[0].get_pixmap(alpha=False).samples, expected_pixels)
                    self.assertIn("最大効率", actual[0].get_text().replace("率", "率"))


if __name__ == "__main__":
    unittest.main()
