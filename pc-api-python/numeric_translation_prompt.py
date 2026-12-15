"""Prompt-only numeric fidelity guidance for PDFTR's Japanese translation."""

DEFAULT_JAPANESE_ROLE = (
    "You are a professional Japanese native translator who needs to "
    "fluently translate text into Japanese."
)

NUMERIC_FIDELITY_RULES = (
    "Scientific and technical translation: Copy all numeric literals and "
    "their notation exactly as written in the source, including digits, "
    "leading signs, decimal separators, grouping commas, powers of ten, "
    "exponents, and adjacent measurement units. Do not round, spell out, "
    "localize, normalize, or reformat numeric literals. In particular, "
    "a decimal point '.' (U+002E) inside a number must remain '.' and must "
    "never become the Japanese sentence period '。' (U+3002) or a fullwidth "
    "period. Example: translate 'conductivity is 3.56 × 10^7 S/m' as "
    "'導電率は3.56 × 10^7 S/m'. Translate "
    "'permeability is 1.26 × 10^-6 H/m' as "
    "'透磁率は1.26 × 10^-6 H/m'. "
    "Preserve mathematical expressions, formulas, existing tags, and "
    "placeholders according to the translation format rules."
)


def with_numeric_fidelity_prompt(translation_config: dict) -> dict:
    """Add instructions for Japanese without modifying source data or output."""
    result = dict(translation_config)
    lang = str(result.get("lang_out") or "").lower().replace("_", "-").split("-", 1)[0]
    if lang != "ja":
        return result
    current = result.get("custom_system_prompt")
    role = current.strip() if isinstance(current, str) and current.strip() else DEFAULT_JAPANESE_ROLE
    result["custom_system_prompt"] = role + "\n\n" + NUMERIC_FIDELITY_RULES
    return result
