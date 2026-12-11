"""Deterministic en->ja Chinese-orthography rejection without text rewriting.

Unicode Han unifies Chinese and Japanese ideographs. We therefore never
identify Chinese by Script=Han or reject common Japanese shinjitai. Instead
we combine official, pinned Unihan simplified-variant candidate data and a
reviewed dictionary of Chinese-context technical terms. Only newly
introduced candidates relative to the source trigger a retry/fail-closed.

This detector cannot prove natural-language quality or semantic translation
fidelity, so do not remove the final PDF review and glossary checks.
"""
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import json
import re
from pathlib import Path
import unicodedata


UNICODE_DATA_VERSION = "17.0.0"
_DATA_DIR = Path(__file__).resolve().parent / "language_data"
_UNIHAN_FILE = _DATA_DIR / "unihan17_simplified_candidates.txt"
_TERMS_FILE = _DATA_DIR / "zh_to_ja_technical_terms.tsv"


@dataclass(frozen=True)
class LeakageIssue:
    kind: str
    value: str
    japanese_hint: str = ""


@lru_cache(maxsize=1)
def simplified_variant_markers() -> frozenset[str]:
    """Unicode 17 Unihan kTraditionalVariant minus Japanese-used JIS/Joyo."""
    codes = []
    with _UNIHAN_FILE.open(encoding="utf-8") as stream:
        for raw in stream:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if not line.startswith("U+"):
                raise ValueError("Malformed pinned Unihan marker data")
            cp = int(line[2:], 16)
            codes.append(chr(cp))
    if len(codes) < 5000 or len(set(codes)) != len(codes):
        raise RuntimeError("Incomplete or duplicate pinned Unicode marker data")
    return frozenset(codes)


@lru_cache(maxsize=1)
def chinese_technical_dictionary() -> tuple[tuple[str, str], ...]:
    """Exact Chinese-context terminology signals and Japanese review hints."""
    mapping = {}
    with _TERMS_FILE.open(encoding="utf-8") as stream:
        for raw in stream:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            key, japanese = line.split("\t", 1)
            key = unicodedata.normalize("NFKC", key.strip())
            japanese = japanese.strip()
            if not key or not japanese or key in mapping:
                raise ValueError("Invalid or duplicate Chinese technical dictionary entry")
            mapping[key] = japanese
    if len(mapping) < 20:
        raise RuntimeError("Pinned Chinese technical term dictionary incomplete")
    return tuple(sorted(mapping.items(), key=lambda t: (-len(t[0]), t[0])))


# JSON serializers may encode CJK characters as ASCII backslash-u escapes.
# Decode only syntactically complete Unicode escapes for comparison, without
# executing a general unicode_escape codec or modifying the returned text.
_JSON_UNICODE_ESCAPE = re.compile(r"(?<!\\)(?:\\u[0-9a-fA-F]{4})+")


def _comparison_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    if chr(92) + "u" not in normalized:
        return normalized

    def _decode(match: re.Match[str]) -> str:
        try:
            return json.loads('"' + match.group(0) + '"')
        except (ValueError, UnicodeError):
            return match.group(0)

    return _JSON_UNICODE_ESCAPE.sub(_decode, normalized)


def detect_chinese_leakage(output: str, source: str) -> tuple[LeakageIssue, ...]:
    """Return only newly introduced Chinese orthography, never transform it.

    Counter subtraction protects original Chinese terms in quotations and
    JSON input fields. NFKC is *comparison only*, preserving original bytes
    and mathematical placeholders in translated output.
    """
    if not isinstance(output, str) or not isinstance(source, str):
        return ()
    translated = _comparison_text(output)
    original = _comparison_text(source)
    introduced = Counter(translated) - Counter(original)
    candidates = simplified_variant_markers()
    issues = [
        LeakageIssue("unihan_variant", char)
        for char in sorted(introduced)
        if introduced[char] > 0 and char in candidates
    ]
    for chinese, japanese in chinese_technical_dictionary():
        if translated.count(chinese) > original.count(chinese):
            issues.append(LeakageIssue("technical_dictionary", chinese, japanese))
    return tuple(issues)


def is_chinese_leakage(output: str, source: str) -> bool:
    return bool(detect_chinese_leakage(output, source))


def japanese_retry_hints(issues: tuple[LeakageIssue, ...]) -> str:
    """Short contextual retranslation hints; no unsafe global replacements."""
    seen = set()
    hints = []
    for issue in issues:
        if issue.japanese_hint and issue.value not in seen:
            hints.append(f"{issue.value} => {issue.japanese_hint}")
            seen.add(issue.value)
        if len(hints) >= 6:
            break
    if not hints:
        return ""
    return "Preferred Japanese scientific terminology: " + "; ".join(hints) + "."
