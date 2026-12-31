#!/usr/bin/env python3
"""Convert a SubRip (.srt) caption file into WebVTT without changing timings."""
from __future__ import annotations
import argparse
import re
from pathlib import Path

TIMING = re.compile(r"^(\d{2}:\d{2}:\d{2}),(\d{3})\s+-->\s+(\d{2}:\d{2}:\d{2}),(\d{3})(.*)$")


def convert(text: str) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out = ["WEBVTT", ""]
    for line in lines:
        m = TIMING.match(line.strip())
        if m:
            out.append(f"{m.group(1)}.{m.group(2)} --> {m.group(3)}.{m.group(4)}{m.group(5)}")
        elif line.strip().isdigit():
            continue
        else:
            out.append(line)
    return "\n".join(out).rstrip() + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    if not args.input.is_file():
        ap.error(f"Input file not found: {args.input}")
    try:
        args.output.write_text(convert(args.input.read_text(encoding="utf-8-sig")), encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        ap.error(str(exc))
    print(f"Wrote {args.output}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
