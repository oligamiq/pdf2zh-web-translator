# Japanese-language quality guard: Unicode + technical dictionary

Source: Unicode 17.0.0 Unihan, https://www.unicode.org/Public/17.0.0/ucd/Unihan.zip .
Pinned Unihan.zip SHA-256: f7a48b2b545acfaa77b2d607ae28747404ce02baefee16396c5d2d7a8ef34b5e .
Offline regeneration command:
python scripts/build_unihan_markers.py --input /path/to/Unihan.zip --output language_data/unihan17_simplified_candidates.txt

The extracted source is licensed as stated in UNICODE-LICENSE.txt; production
does NOT download Unicode data. The full Unihan zip is not packaged.

Unihan kTraditionalVariant identifies characters with traditional variants;
it does NOT identify the language of the text. It includes legitimate
Japanese shinjitai. Subtract Japanese Joyo/Jinmeiyo/JIS-listed codepoints,
so ordinary Japanese is not incorrectly rejected. Each remaining codepoint
is a *candidate* signal, not a universal Chinese language test.

The zh_to_ja_technical_terms.tsv dictionary includes exact Chinese-context
technical phrases (including characters shared between Japanese/Chinese,
such as 参数 and 反射系数) with preferred Japanese alternatives. These are
hints for the retranslation model, never instructions to rewrite the
PDF text or its formulas directly.

The runtime checker normalizes Unicode with NFKC for comparisons ONLY,
and performs source-aware counting to exempt unchanged original Chinese
quotations and JSON. It is deterministic but cannot catch every natural
language or semantic error. Retain the final PDF + glossary language gate.
