"""Fail-closed language check between native PDF completion and job publication.

BabelDOC/pdf2zh-next can complete a 'ja' job even when a fallback provider
writes Simplified Chinese to the auto-generated glossary and the output PDF.
Do not change mathematical layout, glyphs, or text by guessing a replacement.
Instead reject that provider attempt and allow the agent's normal fallback.
"""
import csv
from collections import Counter
from pathlib import Path
import unicodedata

import pymupdf

from wpt_terminology import is_wpt_subject

from japanese_script_guard import detect_chinese_leakage


class TranslationLanguageMismatch(RuntimeError):
    """Output cannot safely be announced as a Japanese translation."""



def _pdf_text(path: Path) -> str:
    with pymupdf.open(str(path)) as doc:
        return "\n".join(page.get_text(sort=False) for page in doc)


def _has_language_contamination(text: str, source: str) -> bool:
    # Shared gate used by each provider fragment before caching and by
    # the completed PDF/auto-glossary before publication. Unicode variants
    # alone cannot distinguish Japanese/Chinese, so use the pinned
    # Japanese-use exclusions and the reviewed domain lexicon together.
    return bool(detect_chinese_leakage(text, source))



def validate_translation_language(
    original_pdf: str | Path, output_dir: str | Path, lang_out: str
) -> None:
    """Validate a fully generated Japanese monolingual PDF and term glossary.

    Preserve other target languages. Require an unambiguous monolingual PDF,
    compare against the original to avoid false alarms on source quotations,
    and inspect the glossary target column independently. Never rewrite text.
    """
    if str(lang_out).lower() not in ("ja", "japanese"):
        return

    out = Path(output_dir)
    monos = sorted(out.glob("*.ja.mono.pdf"))
    if len(monos) != 1:
        raise TranslationLanguageMismatch(
            "日本語の翻訳済みPDFを確認できません。翻訳結果は公開されません。"
        )

    try:
        original = _pdf_text(Path(original_pdf))
        translated = _pdf_text(monos[0])
    except (OSError, ValueError, RuntimeError, pymupdf.FileDataError) as exc:
        raise TranslationLanguageMismatch(
            "翻訳結果の言語検証でPDFの読み取りに失敗しました。"
        ) from exc

    # CJK Compatibility Ideographs are not reliable language identifiers,
    # but newly introduced aliases damage Japanese searching/copying.
    # Check RAW PDF ToUnicode before NFKC erases the evidence.
    def compatibility_characters(text: str) -> Counter[str]:
        return Counter(
            ch for ch in text
            if 0xF900 <= ord(ch) <= 0xFAFF or 0x2F800 <= ord(ch) <= 0x2FA1F
        )

    before = compatibility_characters(original)
    after = compatibility_characters(translated)
    if any(count > before.get(ch, 0) for ch, count in after.items()):
        raise TranslationLanguageMismatch(
            "日本語の翻訳PDFに新しいCJK互換漢字が含まれています。"
            "PDFフォントの文字マップを修正してから公開してください。"
        )

    technical_domain = is_wpt_subject(original)
    # These are unambiguous incorrect technical translations from the
    # observed 14-page public test, not a blanket replacement policy.
    def wrong_science_word(text: str, source: str) -> bool:
        term = source.casefold()
        value = unicodedata.normalize("NFKC", text)
        return (
            ("admittance" in term and "導入率" in value)
            or ("conjugate-image" in term and "共役画像" in value)
        )

    if technical_domain and wrong_science_word(translated, original):
        raise TranslationLanguageMismatch(
            "科学技術用語が誤訳されています。"
            "「アドミタンス」などの専門用語を修正してから公開してください。"
        )

    if _has_language_contamination(translated, original):
        raise TranslationLanguageMismatch(
            "日本語指定の翻訳結果に簡体字中国語が混入しています。"
            "この翻訳プロバイダーの出力は公開しません。"
        )

    # A glossary entry must be compared against *its own source term*:
    # comparing a complete glossary with the whole original PDF could
    # accidentally exempt a newly hallucinated Chinese target using a
    # Chinese quotation elsewhere in the input.
    for path in sorted(out.glob("*.ja.glossary.csv")):
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = csv.DictReader(handle)
                if not rows.fieldnames or not {"source", "target"}.issubset(rows.fieldnames):
                    raise TranslationLanguageMismatch(
                        "翻訳後の専門用語集を検証できません。"
                    )
                for row in rows:
                    if technical_domain and wrong_science_word(
                        row.get("target") or "", row.get("source") or ""
                    ):
                        raise TranslationLanguageMismatch(
                            "専門用語集に誤訳があります。"
                            "「アドミタンス」などの専門用語を修正してから公開してください。"
                        )
                    if _has_language_contamination(
                        row.get("target") or "", row.get("source") or ""
                    ):
                        raise TranslationLanguageMismatch(
                            "日本語の専門用語集に簡体字中国語が混入しています。"
                            "この翻訳プロバイダーの出力は公開しません。"
                        )
        except (OSError, UnicodeError, csv.Error) as exc:
            raise TranslationLanguageMismatch(
                "翻訳後の専門用語集の読み取りに失敗しました。"
            ) from exc
