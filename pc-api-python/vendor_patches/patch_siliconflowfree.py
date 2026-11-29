"""Pinned offline pdf2zh-next 2.10.2 Japanese free-provider source patch.

The upstream translator sends only "ja" without language-specific prompts.
The vendor patch gives the free provider an explicit Japanese target, rejects
new Chinese-only Unicode variants and reviewed Chinese technical phrases
before cache insertion, and retries bad segments a bounded two times. It
never silently edits original text or math/JSON placeholders.
"""
from hashlib import sha256
from pathlib import Path
import sysconfig

UPSTREAM_SHA256 = "df0ce00de901a832525d32640e372e3985c048bbb88e0eb49a66d266950705d9"
ANCHOR = b'    name = "siliconflowfree"\n'
REPLACEMENT = (
    ANCHOR
    + (
        '    # Japanese language, native-script terminology and cache identity.\n'
        '    lang_map = {\n'
        '        "ja": "Japanese (日本語; use Japanese terminology and orthography, NOT Simplified Chinese)",\n'
        '    }\n'
        '\n'
        '    @staticmethod\n'
        '    def _pdftr_script_issues(output: str, original_prompt: str):\n'
        '        from japanese_script_guard import detect_chinese_leakage\n'
        '        return detect_chinese_leakage(output, original_prompt)\n'
        '\n'
    ).encode("utf-8")
)

# Previous Japanese free-provider cache entries may contain Chinese words
# accepted before this new Unicode + dictionary validation.
CACHE_IMPACT_ANCHOR = b'        self.enable_json_mode = False\n'
CACHE_IMPACT_REPLACEMENT = (
    CACHE_IMPACT_ANCHOR
    + b'        if settings.translation.lang_out.lower() == "ja":\n'
    + b'            self.add_cache_impact_parameters("pdftr_ja_script_guard", 3)\n'
)

# Match the entire upstream request block: fail build on vendor drift instead
# of silently losing the script/lexicon check when pdf2zh-next upgrades.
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
            if not self.lang_out.startswith("Japanese ("):
                return message
            issues = self._pdftr_script_issues(message, text)
            if not issues:
                return message
            # Reject before BaseTranslator caches a mixed-language fragment.
            if attempt == 2:
                raise RuntimeError(
                    "Simplified Chinese or Chinese technical terminology "
                    "in Japanese translation after retry"
                )
            from japanese_script_guard import japanese_retry_hints
            hints = japanese_retry_hints(issues)
            logger.warning(
                "SiliconFlowFree returned mixed-language ja output; retrying "
                "with Unicode and Japanese technical dictionary"
            )
            request = dict(request)
            request["text"] = (
                "CRITICAL TARGET LANGUAGE: Japanese (日本語), NOT Simplified "
                "Chinese. The prior response introduced Chinese-only Unicode "
                "variants or Chinese technical vocabulary absent in the source. "
                "Translate afresh using Japanese scientific terminology and "
                "Japanese kanji. "
                + (hints + chr(10) if hints else "")
                + "Examples: second harmonic generation = 第2高調波発生, "
                "capacitance = 静電容量, propagation constant = 伝搬定数. "
                "Preserve all code, math placeholders, HTML tags, JSON arrays "
                "and item IDs unchanged. No comments or explanations. "
                "Original task:" + chr(10) + text
            )
        raise RuntimeError("Unreachable Japanese retry state")
'''.encode("utf-8")


def patch_source(source: bytes) -> bytes:
    if sha256(source).hexdigest() != UPSTREAM_SHA256:
        raise RuntimeError(
            "Unexpected pdf2zh-next SiliconFlowFree source SHA-256; "
            "review the pinned upstream version before changing it"
        )
    for name, anchor in (
        ("class", ANCHOR),
        ("cache", CACHE_IMPACT_ANCHOR),
        ("method", METHOD_ANCHOR),
    ):
        if source.count(anchor) != 1:
            raise RuntimeError("SiliconFlowFree " + name + " patch anchor is not unique")
    patched = (
        source.replace(ANCHOR, REPLACEMENT, 1)
        .replace(CACHE_IMPACT_ANCHOR, CACHE_IMPACT_REPLACEMENT, 1)
        .replace(METHOD_ANCHOR, METHOD_REPLACEMENT, 1)
    )
    compile(patched, "siliconflowfree.py", "exec")
    return patched


def main() -> None:
    root = Path(sysconfig.get_paths()["purelib"])
    target = root / "pdf2zh_next" / "translator" / "translator_impl" / "siliconflowfree.py"
    target.write_bytes(patch_source(target.read_bytes()))
    print("PDFTR_SILICONFLOW_UNICODE_DICTIONARY_VENDOR_PATCH_OK")


if __name__ == "__main__":
    main()
