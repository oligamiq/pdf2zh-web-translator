"""Curated scientific vocabulary selected only for English/Japanese WPT papers.

This is a glossary prompt, not a rule to rewrite finished PDF glyphs or math.
"""
from __future__ import annotations

from pathlib import Path

import pymupdf


_WPT_TERMS = Path(__file__).resolve().parent / "language_data" / "en_to_ja_wpt_technical_terms.csv"
_WPT_DOMAIN_MARKERS = (
    "wireless power transfer",
    "capacitive power transfer",
    "inductive power transfer",
    "wireless energy transfer",
    "wpt system",
    "cpt system",
    "ipt system",
)


def is_wpt_subject(original_text: str) -> bool:
    """Identify the domain from English source text, not target guesses."""
    text = original_text.casefold()
    return any(marker in text for marker in _WPT_DOMAIN_MARKERS)


def glossary_for_translation(
    original_pdf: str | Path, lang_in: str, lang_out: str
) -> Path | None:
    """Use reviewed English technical terms only for recognized WPT subjects."""
    if str(lang_in).lower() not in ("en", "english"):
        return None
    if str(lang_out).lower() not in ("ja", "japanese"):
        return None
    try:
        with pymupdf.open(str(original_pdf)) as pdf:
            # The optional glossary must not alter the primary upload/PDF
            # error handling, nor interfere with synthetic agent tests.
            head = " ".join(
                page.get_text() for page in pdf[: min(3, len(pdf))]
            ).casefold()
    except (OSError, ValueError, RuntimeError, pymupdf.FileDataError):
        return None
    if not is_wpt_subject(head):
        return None
    if not _WPT_TERMS.is_file():
        raise RuntimeError("Curated English-Japanese WPT terms file is absent")
    return _WPT_TERMS
