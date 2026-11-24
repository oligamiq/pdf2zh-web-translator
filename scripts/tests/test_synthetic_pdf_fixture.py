"""Deterministic public-domain, text-only PDF input for PDFTR E2E trials."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class SyntheticPaperTests(unittest.TestCase):
    def test_mock_e2e_runner_accepts_only_pdftr_synthetic_fixture(self):
        from reportlab.pdfgen.canvas import Canvas
        from scripts.test_pdftr_synthetic_e2e import verify_synthetic_paper
        with tempfile.TemporaryDirectory(prefix="pdftr-synthetic-guard-") as directory:
            directory=Path(directory)
            correct=directory/"synthetic.pdf"
            subprocess.run([
                sys.executable,str(REPO/"scripts"/"generate_pdftr_synthetic_paper.py"),
                "--pages","1","--output",str(correct)
            ],check=True,capture_output=True,text=True)
            verify_synthetic_paper(correct)
            wrong=directory/"other.pdf"
            drawing=Canvas(str(wrong))
            drawing.setTitle("Confidential or unrelated paper")
            drawing.drawString(50,700,"An unrelated document must never be logged by mock tests")
            drawing.save()
            with self.assertRaises(ValueError):
                verify_synthetic_paper(wrong)
            with self.assertRaises(ValueError):
                verify_synthetic_paper(directory/"missing.pdf")

    def test_pdf_contains_requested_pages_equations_and_distinct_research_text(self):
        with tempfile.TemporaryDirectory(prefix="pdftr-fixture-") as directory:
            output = Path(directory) / "synthetic_10p.pdf"
            subprocess.run([
                sys.executable, str(REPO / "scripts" / "generate_pdftr_synthetic_paper.py"),
                "--pages", "10", "--output", str(output)
            ], check=True, capture_output=True, text=True)
            self.assertTrue(output.is_file())
            info=subprocess.run(["pdfinfo", str(output)], check=True, capture_output=True, text=True).stdout
            self.assertRegex(info, r"(?m)^Pages:\s+10$")
            self.assertGreater(output.stat().st_size, 7000)
            text=subprocess.run(["pdftotext", "-layout", str(output), "-"], check=True, capture_output=True, text=True).stdout
            self.assertIn("13.56 MHz",text)
            self.assertIn("magnetic resonance wireless power transfer",text.lower())
            self.assertIn("transmission efficiency",text.lower())
            self.assertIn("Table",text)
            self.assertIn("Page 10 / 10",text)
            self.assertIn("This document is synthetic",text)
            self.assertGreater(text.lower().count("measured coupling coefficient"),9)
            self.assertGreater(len(text),8000)


if __name__ == "__main__":
    unittest.main()
