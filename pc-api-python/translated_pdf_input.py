"""Preflight validation for PDFs that BabelDOC has already translated.

BabelDOC 0.7.1 refuses PDFs marked with its translation Producer flag. Reject
them *before* starting a provider so the user sees an actionable error instead
of repeated provider failures and an empty job log.
"""
from __future__ import annotations

import json
from pathlib import Path

import pymupdf


BABELDOC_MARKER = "Translation_generated_by_AI,please_carefully_discern"
USER_MESSAGE = (
    "入力されたPDFはBabelDOCで翻訳済みです。"
    "数式の位置ずれ修正を反映するには、元の未翻訳PDFをアップロードして再翻訳してください。"
)


class AlreadyTranslatedPDFError(ValueError):
    """The input PDF is already translated and cannot be retranslated."""


def reject_previously_translated_pdf(pdf_path: str | Path, log_path: str | Path) -> None:
    """Reject an exact BabelDOC translation marker before selecting an LLM.

    Leave the original file untouched. Invalid PDFs are left to BabelDOC's
    existing input validation, so this preflight cannot expand its role into
    other PDF repair or metadata modification.
    """
    try:
        with pymupdf.open(pdf_path) as document:
            producer = str((document.metadata or {}).get("producer") or "")
    except (FileNotFoundError, pymupdf.FileNotFoundError,
            pymupdf.FileDataError, pymupdf.EmptyFileError):
        # This guard only detects prior BabelDOC translations. Preserve the
        # existing behavior for unavailable/invalid source documents.
        return

    if "BabelDOC" not in producer or BABELDOC_MARKER not in producer:
        return

    event = {
        "type": "error",
        "code": "already_translated_pdf",
        "message": USER_MESSAGE,
    }
    log_file = Path(log_path)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")

    raise AlreadyTranslatedPDFError(USER_MESSAGE)
