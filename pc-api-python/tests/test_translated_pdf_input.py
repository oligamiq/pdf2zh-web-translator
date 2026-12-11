"""Regression: never retry translation providers for already translated BabelDOC PDFs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import pymupdf

from translated_pdf_input import AlreadyTranslatedPDFError, reject_previously_translated_pdf


class PreviouslyTranslatedPDFInputTests(unittest.TestCase):
    def make_pdf(self, folder, producer=None):
        path = Path(folder) / "document.pdf"
        document = pymupdf.open()
        page = document.new_page()
        page.insert_text((50, 50), "Original paper content.")
        if producer is not None:
            document.set_metadata({"producer": producer})
        document.save(path)
        document.close()
        return path

    def test_babeldoc_generated_translated_pdf_is_rejected_and_logged(self):
        with TemporaryDirectory() as folder:
            translated = self.make_pdf(
                folder,
                "BabelDOCv0.7.1_1795851771.4835384_Translation_generated_by_AI,please_carefully_discern",
            )
            event_log = Path(folder) / "job.log"
            with self.assertRaisesRegex(AlreadyTranslatedPDFError, "元の未翻訳PDF"):
                reject_previously_translated_pdf(translated, event_log)

            events = [json.loads(line) for line in event_log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["type"], "error")
            self.assertEqual(events[0]["code"], "already_translated_pdf")
            self.assertIn("元の未翻訳PDF", events[0]["message"])

    def test_original_pdf_is_accepted_without_logging(self):
        with TemporaryDirectory() as folder:
            original = self.make_pdf(folder, "Acrobat Distiller 8.0.0; modified using iText")
            log = Path(folder) / "job.log"
            self.assertIsNone(reject_previously_translated_pdf(original, log))
            self.assertFalse(log.exists())

    def test_babeldoc_without_translation_flag_is_not_rejected(self):
        with TemporaryDirectory() as folder:
            original = self.make_pdf(folder, "BabelDOC-tooling only")
            log = Path(folder) / "job.log"
            self.assertIsNone(reject_previously_translated_pdf(original, log))
            self.assertFalse(log.exists())

    def test_not_rejected_based_only_on_japanese_text(self):
        with TemporaryDirectory() as folder:
            original = self.make_pdf(folder, "Some other producer")
            log = Path(folder) / "job.log"
            self.assertIsNone(reject_previously_translated_pdf(original, log))

    def test_missing_pdf_is_left_to_existing_engine_validation(self):
        with TemporaryDirectory() as folder:
            log = Path(folder) / "job.log"
            self.assertIsNone(reject_previously_translated_pdf(
                Path(folder) / "not-present.pdf", log,
            ))
            self.assertFalse(log.exists())

    def test_existing_log_is_appended_without_overwrite(self):
        with TemporaryDirectory() as folder:
            translated = self.make_pdf(
                folder, "BabelDOCv0.7.1_Translation_generated_by_AI,please_carefully_discern"
            )
            log = Path(folder) / "job.log"
            log.write_text("prior line\n", encoding="utf-8")
            with self.assertRaises(AlreadyTranslatedPDFError):
                reject_previously_translated_pdf(translated, log)
            self.assertTrue(log.read_text(encoding="utf-8").startswith("prior line\n"))


if __name__ == "__main__":
    unittest.main()
