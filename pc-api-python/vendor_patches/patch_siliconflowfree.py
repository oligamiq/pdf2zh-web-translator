"""Deterministic offline vendor fix for pdf2zh-next 2.10.2's ja prompt.

The built-in SiliconFlowFree translator inherits an empty lang_map and sends
"translate into ja" to a third-party free LLM proxy. Give the LLM an explicit
Japanese instruction and segregate old (possibly Chinese) cache entries using
BaseTranslator's lang_out-dependent cache key.
"""
from hashlib import sha256
from pathlib import Path
import sysconfig


UPSTREAM_SHA256 = "df0ce00de901a832525d32640e372e3985c048bbb88e0eb49a66d266950705d9"
ANCHOR = b'    name = "siliconflowfree"\n'
REPLACEMENT = (
    ANCHOR
    + (
        '    # Explicit language name and cache partition for Japanese jobs.\n'
        '    lang_map = {\n'
        '        "ja": "Japanese (\u65e5\u672c\u8a9e; use Japanese terminology and orthography, NOT Simplified Chinese)",\n'
        '    }\n'
        '\n'
        '    @staticmethod\n'
        '    def _pdftr_new_simplified_character(output: str, original_prompt: str) -> bool:\n'
        '        # High-confidence Simplified-only glyphs, not ordinary shared kanji.\n'
        '        suspicious = (\n'
        '            "传电谐线频压对设这们说发气为从过关业经进变验观应边张级趋继围载类价术"\n'
        '            "实场时无产层值显减极规针络结离试处员简标损权误"\n'
        '        )\n'
        '        return isinstance(output, str) and isinstance(original_prompt, str) and any(\n'
        '            output.count(ch) > original_prompt.count(ch) for ch in suspicious\n'
        '        )\n'
        '\n'
    ).encode("utf-8")
)

# Isolate translations produced by the previous, non-validating vendor patch
# from the per-paragraph caches used by pdf2zh-next.
CACHE_IMPACT_ANCHOR = b'        self.enable_json_mode = False\n'
CACHE_IMPACT_REPLACEMENT = (
    CACHE_IMPACT_ANCHOR
    + b'        if settings.translation.lang_out.lower() == "ja":\n'
    + b'            self.add_cache_impact_parameters("pdftr_ja_script_guard", 2)\n'
)

# The pinned upstream method's HTTP request code is intentionally matched in
# full so vendor drift fails the Docker image build instead of silently skipping
# the Japanese quality check.
METHOD_ANCHOR = b'''        response = self.client.post(
            self.url,
            json=request,
            timeout=60,
        )
        if response.status_code == 429:
            raise RateLimitError
        response.raise_for_status()
        message = response.json()["content"]
        message = self._remove_cot_content(message)
        return message
'''
METHOD_REPLACEMENT = '''        for attempt in range(3):
            response = self.client.post(
                self.url,
                json=request,
                timeout=60,
            )
            if response.status_code == 429:
                raise RateLimitError
            response.raise_for_status()
            message = self._remove_cot_content(response.json()["content"])
            if (
                not self.lang_out.startswith("Japanese (")
                or not self._pdftr_new_simplified_character(message, text)
            ):
                return message
            # Do not cache a Chinese-contaminated paragraph or glossary JSON.
            # Give the free provider two bounded chances to retranslate.
            if attempt == 2:
                raise RuntimeError(
                    "Simplified Chinese in Japanese translation after retry"
                )
            logger.warning(
                "SiliconFlowFree returned mixed-language ja output; retrying"
            )
            request = dict(request)
            request["text"] = (
                "CRITICAL TARGET LANGUAGE: Japanese (日本語), NOT Simplified "
                "Chinese. Translate afresh using Japanese scientific terminology "
                "and Japanese kanji. For example: second harmonic generation = "
                "第2高調波発生, capacitance = 静電容量, propagation constant = "
                "伝搬定数. Preserve all code, math placeholders and JSON output "
                "structure. No comments or explanations. Original task:\\n"
                + text
            )
        raise RuntimeError("Unreachable Japanese retry state")
'''.encode('utf-8')


def patch_source(source: bytes) -> bytes:
    actual = sha256(source).hexdigest()
    if actual != UPSTREAM_SHA256:
        raise RuntimeError(
            "Unexpected pdf2zh-next SiliconFlowFree source SHA-256; "
            "review the pinned upstream version before changing it"
        )
    if source.count(ANCHOR) != 1:
        raise RuntimeError("SiliconFlowFree class name anchor is not unique")
    if source.count(CACHE_IMPACT_ANCHOR) != 1:
        raise RuntimeError("SiliconFlowFree cache anchor is not unique")
    if source.count(METHOD_ANCHOR) != 1:
        raise RuntimeError("Pinned SiliconFlowFree HTTP method has changed")
    return (
        source.replace(ANCHOR, REPLACEMENT, 1)
              .replace(CACHE_IMPACT_ANCHOR, CACHE_IMPACT_REPLACEMENT, 1)
              .replace(METHOD_ANCHOR, METHOD_REPLACEMENT, 1)
    )


def main() -> None:
    root = Path(sysconfig.get_paths()["purelib"])
    target = root / "pdf2zh_next" / "translator" / "translator_impl" / "siliconflowfree.py"
    source = target.read_bytes()
    target.write_bytes(patch_source(source))
    print("PDFTR_SILICONFLOW_JAPANESE_VENDOR_PATCH_OK")


if __name__ == "__main__":
    main()
