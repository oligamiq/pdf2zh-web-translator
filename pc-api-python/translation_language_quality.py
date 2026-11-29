"""Fail-closed language check between native PDF completion and job publication.

BabelDOC/pdf2zh-next can complete a 'ja' job even when a fallback provider
writes Simplified Chinese to the auto-generated glossary and the output PDF.
Do not change mathematical layout, glyphs, or text by guessing a replacement.
Instead reject that provider attempt and allow the agent's normal fallback.
"""
from collections import Counter
import csv
from pathlib import Path
import re

import pymupdf


class TranslationLanguageMismatch(RuntimeError):
    """Output cannot safely be announced as a Japanese translation."""


# High-confidence Simplified Chinese-only forms. Exclude ordinary Japanese
# shinjitai shared with Chinese (e.g. 国, 学, 数, 体, 号, 参, 点).
SIMPLIFIED_ONLY = frozenset(
    "传电谐线频压对设这们说发气为从过关业经进变验观应边张级趋继围载类价术"
    "实场时无产层值显减极规针络结离试处员简标损权误"
)

# Strong technical signals even when only one Chinese-specific character occurs.
CHINESE_TECHNICAL_TERMS = (
    re.compile(r"传\s*播\s*常\s*数"),
    re.compile(r"电\s*容"),
    re.compile(r"谐\s*波"),
    re.compile(r"传\s*输\s*线"),
)


def _pdf_text(path: Path) -> str:
    with pymupdf.open(str(path)) as doc:
        return "\n".join(page.get_text(sort=False) for page in doc)


def _new_simplified_characters(text: str, source: str) -> int:
    left = Counter(source)
    right = Counter(text)
    return sum(max(0, right[ch] - left[ch]) for ch in SIMPLIFIED_ONLY)


def _contains_new_chinese_term(text: str, source: str) -> bool:
    return any(
        bool(pattern.search(text)) and not bool(pattern.search(source))
        for pattern in CHINESE_TECHNICAL_TERMS
    )


def _has_language_contamination(text: str, source: str) -> bool:
    return (
        _new_simplified_characters(text, source) >= 2
        or _contains_new_chinese_term(text, source)
    )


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

    if _has_language_contamination(translated, original):
        raise TranslationLanguageMismatch(
            "日本語指定の翻訳結果に簡体字中国語が混入しています。"
            "この翻訳プロバイダーの出力は公開しません。"
        )

    for path in sorted(out.glob("*.ja.glossary.csv")):
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = csv.DictReader(handle)
                if not rows.fieldnames or "target" not in rows.fieldnames:
                    raise TranslationLanguageMismatch(
                        "翻訳後の専門用語集を検証できません。"
                    )
                target_terms = "\n".join((row.get("target") or "") for row in rows)
        except (OSError, UnicodeError, csv.Error) as exc:
            raise TranslationLanguageMismatch(
                "翻訳後の専門用語集の読み取りに失敗しました。"
            ) from exc
        if _has_language_contamination(target_terms, original):
            raise TranslationLanguageMismatch(
                "日本語の専門用語集に簡体字中国語が混入しています。"
                "この翻訳プロバイダーの出力は公開しません。"
            )
