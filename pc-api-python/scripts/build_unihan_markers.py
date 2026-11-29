#!/usr/bin/env python3
"""Build a pinned, offline Unihan simplified-variant candidate list.

Unihan does not label the language of each text. Exclude Japanese-used
Joyo/Jinmeiyo/JIS characters to avoid rejecting ordinary shinjitai.
"""
import argparse
from hashlib import sha256
from pathlib import Path
import zipfile

UNICODE_VERSION = "17.0.0"
OFFICIAL_ZIP_SHA256 = "f7a48b2b545acfaa77b2d607ae28747404ce02baefee16396c5d2d7a8ef34b5e"
JAPANESE_PROPERTIES = {"kJoyoKanji", "kJinmeiyoKanji", "kJis0", "kJis1"}


def build(source: Path) -> str:
    if sha256(source.read_bytes()).hexdigest() != OFFICIAL_ZIP_SHA256:
        raise ValueError("Unexpected Unicode 17.0.0 Unihan zip checksum")
    with zipfile.ZipFile(source) as archive:
        variants = archive.read("Unihan_Variants.txt").decode("utf-8")
        mappings = archive.read("Unihan_OtherMappings.txt").decode("utf-8")
    assert "# Unicode Version 17.0.0" in variants
    assert "# Unicode Version 17.0.0" in mappings
    simplified = set()
    japanese = set()
    for line in variants.splitlines():
        if not line.startswith("U+"):
            continue
        cp, name, _ = line.split("\t", 2)
        if name == "kTraditionalVariant":
            simplified.add(int(cp[2:], 16))
    for line in mappings.splitlines():
        if not line.startswith("U+"):
            continue
        cp, name, _ = line.split("\t", 2)
        if name in JAPANESE_PROPERTIES:
            japanese.add(int(cp[2:], 16))
    candidates = sorted(simplified - japanese)
    assert len(candidates) >= 5000, f"Unexpected candidate count: {len(candidates)}"
    return (
        "# Derived from Unicode 17.0.0 Unihan_Variants.txt kTraditionalVariant\n"
        "# Excluding kJoyoKanji, kJinmeiyoKanji, kJis0, kJis1 from Unihan_OtherMappings.txt\n"
        "# Unihan.zip sha256: " + OFFICIAL_ZIP_SHA256 + "\n"
        "# Generated; do not edit directly. See scripts/build_unihan_markers.py\n"
        "# Each line is a codepoint; these are candidate signals, not a language guarantee.\n"
        + "".join(f"U+{cp:04X}\n" for cp in candidates)
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    ns = p.parse_args()
    generated = build(ns.input)
    ns.output.parent.mkdir(parents=True, exist_ok=True)
    ns.output.write_text(generated, encoding="utf-8")
    print("Unihan17 markers", len(generated.splitlines()) - 5, "sha256", sha256(generated.encode()).hexdigest())


if __name__ == "__main__":
    main()
