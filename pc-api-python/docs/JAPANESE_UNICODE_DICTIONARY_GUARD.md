# PDFTR Japanese Unicode and terminology quality gate

## Requirement and authority

2026-11-30 user request (verbatim):
「Unicodeとか辞書とかを利用して中国語を使うミスを排除できるようにしといて」

Implementation policy: A Japanese translation must not be published if the
provider introduces Chinese simplified-only orthography or known Chinese
technical phrases. Do not blanket-ban Han characters: Unicode unifies CJK
characters across Japanese/Chinese/Korean, and Japanese uses shinjitai.
Do not automatically rewrite an already-typeset PDF or formula placeholders.

## Layers

1. **Unicode 17.0 Unihan variant data.** The offline-generated
   language_data/unihan17_simplified_candidates.txt contains 6,114
   kTraditionalVariant candidates, excluding any codepoint listed under
   Unihan kJoyoKanji, kJinmeiyoKanji, kJis0 or kJis1. The official source
   SHA-256 is pinned. Reproducible generator and Unicode data license are
   bundled. No network access is required at translation time.
2. **Chinese -> Japanese scientific-term dictionary.**
   language_data/zh_to_ja_technical_terms.tsv includes exact-context
   technical phrases such as 参数 -> パラメータ, 反射系数 -> 反射係数,
   相位 -> 位相 and 信号传播常数 -> 信号伝搬定数. Dictionary triggers
   are particularly useful where all glyphs are shared Han characters.
3. **Source-aware scanner.** japanese_script_guard.py normalizes NFKC,
   recognizes JSON Unicode escaping for comparison and checks newly
   introduced orthographic candidates / dictionary phrases relative to
   the original input. Legitimate Japanese Joyo/JIS kanji, unchanged
   Chinese source quotations, JSON ids and math placeholders are not
   rewritten or rejected solely for their script.
4. **Provider-level retry.** The byte-pinned pdf2zh-next 2.10.2
   SiliconFlowFree vendor patch checks each returned translation before
   BaseTranslator caches it. An invalid Japanese response triggers up to
   two additional requests with context-specific Japanese terminology.
   Persistent contamination aborts the provider attempt rather than
   caching corrupted Japanese text. JSON requestJsonMode is preserved.
   A versioned cache discriminator pdftr_ja_script_guard=3 prevents
   reusing outputs generated under the older validator.
5. **Publication gate.** translation_language_quality.py applies the
   exact same scanner to the finished Japanese monolingual PDF and
   compares each auto-glossary target against that entry's own source.
   This eliminates the previous hole where a source PDF quotation
   could incorrectly exempt an unrelated Chinese glossary target.
   The agent must report failed/deferred, never success, when this gate fails.

## Evidence and required tests

- Red against the previous 6204274 candidate: a novel Unihan character,
  shared-Han Chinese technical terms, JSON-escaped Chinese, glossary and
  publication violations were accepted. User-facing output can contain
  Chinese even if the generic target is ja.
- Green for independent scanner, PDF+glossary acceptance and provider retry
  unit tests. The agent-level synthetic job test must prove /failed and
  must not send /succeeded.
- Run the complete product suite after changes; verify the patched
  official upstream SHA and the in-image Python import.
- The mathematical layout geometry tests for radical overbars on original
  paper pages 2 and 3 are independent release gates. This quality feature
  must not change the native formula layout or paper preprocessing.
- Then run a fresh real SiliconFlowFree en->ja 11-page paper translation
  with auto glossary; require zero new script/dictionary markers, correct
  line geometry and visible PDF rendering. Do not deploy production
  or touch Cloudflare without separate per-task authorization.

## Limitations

Unicode does not define a general Chinese-vs-Japanese switch for unified
Han characters. The conservative term dictionary is intentionally reviewed
and incomplete. Legitimate rare Japanese glyphs not listed by the Unihan
Japanese-use categories could cause a retry; unrelated Chinese collocations
not in the dictionary could evade detection. Source-aware comparisons
may be ambiguous if one phrase is repurposed, so output QA remains essential.

This gate is designed to **avoid publishing known-bad translations**, not
to claim error-free Japanese or substitute for semantic peer review.
