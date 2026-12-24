#!/usr/bin/env python3
"""Step 1 CLI: Inventory all files in an input directory with hashes, permissions,
magic bytes, encoding diagnostics, extracted text, raw metadata, and admin notes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from text_extractors import scan_directory


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan a research material directory and extract evidence-grounded inventory.")
    parser.add_argument("--input-dir", required=True, help="Directory containing source research files.")
    parser.add_argument("--out", required=True, help="Output path for inventory JSON.")
    parser.add_argument("--enable-ocr", action="store_true", help="Attempt pdftoppm+tesseract OCR on scanned PDFs without text layer.")
    args = parser.parse_args(argv)

    input_dir = Path(args.input_dir)
    if not input_dir.exists() or not input_dir.is_dir():
        print(f"ERROR: input directory does not exist or is not a directory: {input_dir}", file=sys.stderr)
        return 2

    inv = scan_directory(input_dir, enable_ocr=args.enable_ocr)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(inv, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "input_dir": str(input_dir.resolve()),
                "total_files": inv["total_files"],
                "out": str(out_path.resolve()),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
