"""Scientific terms in PDFTR en->ja use the trusted glossary before auto-extraction."""
from pathlib import Path
import csv
import tempfile
import unittest

import pymupdf

from translation_language_quality import TranslationLanguageMismatch, validate_translation_language
from wpt_terminology import glossary_for_translation


def pdf(path: Path, text: str):
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((65, 92), text, fontname="helv", fontsize=12)
        doc.save(str(path))


class TechnicalTerminologyTests(unittest.TestCase):
    def test_only_english_to_japanese_wpt_inputs_get_curated_glossary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "wpt.pdf"
            pdf(source, "Capacitive power transfer: source admittance and impedance matching.")
            path = glossary_for_translation(source, "en", "ja")
            self.assertTrue(path.is_file())
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            terms = {row["source"].lower(): row["target"] for row in rows}
            self.assertEqual(terms["admittance"], "アドミタンス")
            self.assertEqual(terms["source admittance"], "電源側アドミタンス")
            self.assertEqual(terms["input admittance"], "入力アドミタンス")
            self.assertEqual(len(terms), len(rows))
            self.assertIsNone(glossary_for_translation(source, "en", "de"))
            self.assertIsNone(glossary_for_translation(source, "ja", "ja"))
            other = root / "other.pdf"
            pdf(other, "This paper studies botany, ocean tides and ocean salinity.")
            self.assertIsNone(glossary_for_translation(other, "en", "ja"))

    def test_optional_technical_glossary_does_not_preempt_existing_file_errors_or_fake_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(glossary_for_translation(root / "not-yet-uploaded.pdf", "en", "ja"))
            stub = root / "synthetic.pdf"
            stub.write_bytes(b"synthetic mock input")
            self.assertIsNone(glossary_for_translation(stub, "en", "ja"))

    def test_user_authoritative_glossary_is_not_hidden_by_auto_extracted_terms(self):
        try:
            from babeldoc.format.pdf.translation_config import SharedContextCrossSplitPart
            from babeldoc.glossary import Glossary, GlossaryEntry
        except ImportError:
            self.skipTest("upstream BabelDOC glossary integration needs full backend dependencies")
        authority = Glossary("reviewed_science", [GlossaryEntry("admittance", "アドミタンス")])
        fallback = Glossary("automatic", [GlossaryEntry("admittance", "導入率"), GlossaryEntry("capacitance", "静電容量")])
        ctx = SharedContextCrossSplitPart()
        ctx.initialize_glossaries([authority])
        ctx.auto_extracted_glossary = fallback
        choices = ctx.get_glossaries_for_translation(True)
        all_entries = [
            (g.name, x.source, x.target)
            for g in choices for x in g.entries
        ]
        self.assertIn(("reviewed_science", "admittance", "アドミタンス"), all_entries)
        self.assertNotIn(("automatic", "admittance", "導入率"), all_entries)
        self.assertIn(("automatic", "capacitance", "静電容量"), all_entries)

    def test_bad_admittance_translation_must_fail_before_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "input.pdf"
            pdf(source, "Capacitive power transfer source admittance is measured.")
            out = root / "out"
            out.mkdir()
            pdf(out / "input.no_watermark.ja.mono.pdf", "The admittance is wrongly translated.")
            (out / "input.no_watermark.ja.glossary.csv").write_text(
                "source,target,tgt_lng\nadmittance,導入率,\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(TranslationLanguageMismatch, "アドミタンス"):
                validate_translation_language(source, out, "ja")

    def test_domain_unrelated_glossary_can_still_contain_unrelated_admittance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "input.pdf"
            pdf(source, "Botany soil analysis data.")
            out = root / "out"
            out.mkdir()
            pdf(out / "input.no_watermark.ja.mono.pdf", "Japanese-text")
            (out / "input.no_watermark.ja.glossary.csv").write_text(
                "source,target,tgt_lng\nadmittance,導入率,\n",
                encoding="utf-8",
            )
            validate_translation_language(source, out, "ja")


if __name__ == "__main__":
    unittest.main()
