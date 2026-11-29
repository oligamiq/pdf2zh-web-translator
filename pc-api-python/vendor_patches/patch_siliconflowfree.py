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
    ).encode("utf-8")
)


def patch_source(source: bytes) -> bytes:
    actual = sha256(source).hexdigest()
    if actual != UPSTREAM_SHA256:
        raise RuntimeError(
            "Unexpected pdf2zh-next SiliconFlowFree source SHA-256; "
            "review the pinned upstream version before changing it"
        )
    if source.count(ANCHOR) != 1:
        raise RuntimeError("SiliconFlowFree class name anchor is not unique")
    return source.replace(ANCHOR, REPLACEMENT, 1)


def main() -> None:
    root = Path(sysconfig.get_paths()["purelib"])
    target = root / "pdf2zh_next" / "translator" / "translator_impl" / "siliconflowfree.py"
    source = target.read_bytes()
    target.write_bytes(patch_source(source))
    print("PDFTR_SILICONFLOW_JAPANESE_VENDOR_PATCH_OK")


if __name__ == "__main__":
    main()
