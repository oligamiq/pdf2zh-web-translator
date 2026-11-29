#!/usr/bin/env python3
"""Verify the PDFTR reference paper's inline radical bar survives Japanese reflow.

Requires PyMuPDF. Original paper page 2 has a vector rectangle (18.42 x 0.42
pt) above image-based glyphs. This checks that the rectangle relocates with
the distinctive xref 279 radical glyph rather than merely remaining at its
old source location. Execute with: python script.py source-page-2.pdf out.pdf
"""
import argparse
import sys

import pymupdf

SOURCE_BAR = pymupdf.Rect(428.82, 222.48002, 447.24, 222.90)
SOURCE_RADICAL = pymupdf.Rect(421.157, 222.417, 429.6688, 232.476)
RADICAL_XREF = 279


def distance(rect, target):
    return abs(rect.x0 - target.x0) + abs(rect.y0 - target.y0)


def find_source_bar(page):
    bars = [
        d["rect"] for d in page.get_drawings()
        if 2 < d["rect"].width < 90 and 0 < d["rect"].height < 1
    ]
    found = [r for r in bars if distance(r, SOURCE_BAR) < 0.6]
    if len(found) != 1:
        raise AssertionError(f"source bar not uniquely identified: {found}")
    return found[0]


def validate(src, dst):
    src_page = src[0]
    dst_page = dst[0]
    original_bar = find_source_bar(src_page)
    source_radical = min(
        src_page.get_image_rects(RADICAL_XREF),
        key=lambda r: distance(r, SOURCE_RADICAL),
    )
    output_radical = min(
        dst_page.get_image_rects(RADICAL_XREF),
        key=lambda r: distance(r, source_radical),
    )
    sx = output_radical.width / source_radical.width
    sy = output_radical.height / source_radical.height
    expected = pymupdf.Rect(
        output_radical.x0 + (original_bar.x0 - source_radical.x0) * sx,
        output_radical.y0 + (original_bar.y0 - source_radical.y0) * sy,
        output_radical.x0 + (original_bar.x1 - source_radical.x0) * sx,
        output_radical.y0 + (original_bar.y1 - source_radical.y0) * sy,
    )
    candidates = [
        d["rect"] for d in dst_page.get_drawings()
        if d["rect"].width > 2 and 0 < d["rect"].height < 1
    ]
    matched = [
        r for r in candidates if abs(r.x0 - expected.x0) < 1.5
        and abs(r.x1 - expected.x1) < 1.5
        and abs(r.y0 - expected.y0) < 1.5
        and abs(r.y1 - expected.y1) < 1.5
    ]
    print("Original radical image:", source_radical)
    print("Moved radical image:", output_radical)
    print("Expected moved bar:", expected)
    print("Matched bar:", matched)
    print("Drawing objects: source=", len(src_page.get_drawings()),
          " output=", len(dst_page.get_drawings()))
    if len(matched) != 1:
        raise AssertionError("radical top bar missing or improperly positioned")
    print("PASS: radical overbar moved together with its glyphs")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source")
    ap.add_argument("output")
    args = ap.parse_args()
    with pymupdf.open(args.source) as a, pymupdf.open(args.output) as b:
        if len(a) != 1 or len(b) != 1:
            sys.exit("single-page PDFs expected")
        validate(a, b)
