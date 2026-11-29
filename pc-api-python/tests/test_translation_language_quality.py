import tempfile
import unittest
from pathlib import Path

import pymupdf

from translation_language_quality import (
    TranslationLanguageMismatch,
    validate_translation_language,
)


def pdf(path, body):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 90), body, fontname="china-s", fontsize=12)
    doc.save(str(path))
    doc.close()
    return path


class TranslationLanguageQualityTests(unittest.TestCase):
    def test_mixed_chinese_glossary_rejected_before_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = pdf(root / "original.pdf", "Signal propagation constant")
            output = root / "out"
            output.mkdir()
            pdf(output / "input.no_watermark.ja.mono.pdf", "信号伝搬定数です")
            (output / "input.no_watermark.ja.glossary.csv").write_text(
                "source,target,tgt_lng\nsignal propagation constant,信号传播常数,\ncapacitance,电容,\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(TranslationLanguageMismatch, "簡体字中国語"):
                validate_translation_language(src, output, "ja")

    def test_simplified_chinese_in_pdf_rejected_even_when_glossary_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = pdf(root / "original.pdf", "Signal propagation constant")
            output = root / "out"
            output.mkdir()
            pdf(output / "input.no_watermark.ja.mono.pdf", "信号传播常数电容")
            (output / "input.no_watermark.ja.glossary.csv").write_text(
                "source,target,tgt_lng\nsignal propagation constant,信号伝搬定数,\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(TranslationLanguageMismatch, "簡体字中国語"):
                validate_translation_language(src, output, "ja")

    def test_unihan_single_novel_simplified_character_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = pdf(root / "original.pdf", "optical fiber")
            out = root / "out"
            out.mkdir()
            pdf(out / "input.no_watermark.ja.mono.pdf", "光缆です")
            with self.assertRaisesRegex(TranslationLanguageMismatch, "簡体字中国語"):
                validate_translation_language(source, out, "ja")

    def test_shared_kanji_technical_term_rejected_in_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = pdf(root / "original.pdf", "The parameter is 42")
            out = root / "out"
            out.mkdir()
            pdf(out / "input.no_watermark.ja.mono.pdf", "測定参数は42です")
            with self.assertRaisesRegex(TranslationLanguageMismatch, "簡体字中国語"):
                validate_translation_language(source, out, "ja")

    def test_glossary_target_dictionary_rejects_shared_han_term(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = pdf(root / "original.pdf", "The reflection coefficient")
            out = root / "out"
            out.mkdir()
            pdf(out / "input.no_watermark.ja.mono.pdf", "反射係数")
            (out / "input.no_watermark.ja.glossary.csv").write_text(
                "source,target,tgt_lng\nreflection coefficient,反射系数,\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(TranslationLanguageMismatch, "簡体字中国語"):
                validate_translation_language(source, out, "ja")

    def test_chinese_quote_elsewhere_cannot_exempt_bad_glossary_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = pdf(root / "original.pdf", "Original quoted term 参数")
            out = root / "out"
            out.mkdir()
            pdf(out / "input.no_watermark.ja.mono.pdf", "引用した中国語は参数です。")
            (out / "input.no_watermark.ja.glossary.csv").write_text(
                "source,target,tgt_lng\nparameter,参数,\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(TranslationLanguageMismatch, "簡体字中国語"):
                validate_translation_language(source, out, "ja")

    def test_valid_japanese_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = pdf(root / "original.pdf", "Signal propagation constant")
            output = root / "out"
            output.mkdir()
            pdf(output / "input.no_watermark.ja.mono.pdf", "信号伝搬定数です。静電容量です。")
            (output / "input.no_watermark.ja.glossary.csv").write_text(
                "source,target,tgt_lng\nsignal propagation constant,信号伝搬定数,\ncapacitance,静電容量,\n", encoding="utf-8"
            )
            validate_translation_language(src, output, "ja")

    def test_non_japanese_targets_are_not_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=pdf(root/"original.pdf","English source")
            output=root/"out"
            output.mkdir()
            pdf(output/"input.zh-cn.mono.pdf","信号传播常数电容")
            validate_translation_language(src, output, "zh-cn")

    def test_missing_japanese_pdf_does_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=pdf(root/"original.pdf","English source")
            output=root/"out"
            output.mkdir()
            with self.assertRaises(TranslationLanguageMismatch):
                validate_translation_language(src, output, "ja")

    def test_original_simplified_chinese_not_double_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = pdf(root / "original.pdf", "信号传播常数")
            output = root / "out"
            output.mkdir()
            pdf(output / "input.no_watermark.ja.mono.pdf", "信号传播常数")
            validate_translation_language(src, output, "ja")


if __name__ == "__main__":
    unittest.main()
