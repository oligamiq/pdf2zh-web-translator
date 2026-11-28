#!/usr/bin/env python3
"""Regression gate: compare image math instances before/after BabelDOC reflow.

Usage:
  python tests/verify_babeldoc_inline_math_pdf.py source.pdf output.pdf \
      --min-moved 20 --min-japanese 20

The fixture PDF and translated output must have the same page count and the
same PDF image xref IDs. This verifies preservation, not semantic translation.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import re

import pymupdf


def image_locations(page):
    locations = Counter()
    for (xref, *_) in page.get_images(full=True):
        for rectangle in page.get_image_rects(xref):
            geometry = tuple(round(value, 2) for value in rectangle)
            locations[(xref, geometry)] += 1
    return locations


def small_math_glyph_counts(locations):
    return sum(
        count
        for (_, (x1, y1, x2, y2)), count in locations.items()
        if 0 < x2 - x1 < 12 and 0 < y2 - y1 < 15
    )


def by_xref(locations):
    counts = Counter()
    for (xref, _), count in locations.items():
        counts[xref] += count
    return counts


def compare(source, output):
    originals = image_locations(source)
    generated = image_locations(output)
    newpositions = generated - originals
    removedpositions = originals - generated
    text = output.get_text()
    return {
        "input_images": sum(originals.values()),
        "output_images": sum(generated.values()),
        "input_glyph_images": small_math_glyph_counts(originals),
        "output_glyph_images": small_math_glyph_counts(generated),
        "same_xref_counts": by_xref(originals) == by_xref(generated),
        "moved_image_instances": sum(removedpositions.values()),
        "new_image_positions": sum(newpositions.values()),
        "japanese_characters": len(
            re.findall(r"[\u3040-\u30ff\u3400-\u9fff]", text)
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument("--min-moved", type=int, default=1)
    parser.add_argument("--min-japanese", type=int, default=0)
    args = parser.parse_args()
    source = pymupdf.open(args.source)
    output = pymupdf.open(args.output)
    if len(source) != len(output):
        raise SystemExit("FAIL: page count changed")
    results = [compare(s, t) for s, t in zip(source, output)]
    print(json.dumps(results, ensure_ascii=False, indent=2))
    errors = []
    for i, record in enumerate(results, 1):
        if record["input_images"] != record["output_images"]:
            errors.append(f"page {i}: some images missing or duplicated")
        if record["input_glyph_images"] != record["output_glyph_images"]:
            errors.append(f"page {i}: formula-sized images missing or duplicated")
        if not record["same_xref_counts"]:
            errors.append(f"page {i}: image XObject identities changed")
        if record["moved_image_instances"] < args.min_moved:
            errors.append(f"page {i}: only {record['moved_image_instances']} images moved")
        if record["japanese_characters"] < args.min_japanese:
            errors.append(f"page {i}: Japanese text not rendered")
    if errors:
        raise SystemExit("FAIL: " + "; ".join(errors))
    print("PASS: all source image instances preserved, formula groups moved")


if __name__ == "__main__":
    main()
