#!/usr/bin/env python3
"""Temporary synthetic PDF fixture builders for offline self-tests.

All generated PDFs live ONLY inside caller-provided temporary directories and are
deleted immediately after tests complete so the Skill package remains 100% UTF-8 text.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import List, Tuple


def _make_minimal_png_bytes(width: int = 120, height: int = 60, rgb: Tuple[int, int, int] = (210, 225, 240)) -> bytes:
    """Create a valid uncompressed-filter PNG byte stream using only Python stdlib."""
    def png_chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + chunk_type + data + struct.pack("!I", crc)

    raw_rows = bytearray()
    row_pixels = bytes(rgb) * width
    for _ in range(height):
        raw_rows.append(0)  # filter type 0
        raw_rows.extend(row_pixels)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", idat)
        + png_chunk(b"IEND", b"")
    )


def build_pure_python_minimal_pdf(out_path: Path, lines: List[str]) -> Path:
    """Write a minimal valid single-page PDF using only Python stdlib (no PyMuPDF required)."""
    stream_cmds = ["BT", "/F1 11 Tf"]
    y = 740
    for ln in lines:
        esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream_cmds.append(f"1 0 0 1 72 {y} Tm ({esc}) Tj")
        y -= 18
    stream_cmds.append("ET")
    stream_bytes = ("\n".join(stream_cmds) + "\n").encode("latin-1", errors="replace")

    objs: List[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        b"5 0 obj\n<< /Length " + str(len(stream_bytes)).encode("ascii") + b" >>\nstream\n" + stream_bytes + b"endstream\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objs) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    out_path.write_bytes(bytes(pdf))
    return out_path


def _draw_vector_table(
    page,
    x0: float,
    y0: float,
    col_widths: List[float],
    row_height: float,
    rows: List[List[str]],
    header_rows: int = 1,
) -> float:
    """Draw a vector-ruled table with grid lines and cell text on a PyMuPDF page."""
    import fitz  # type: ignore

    total_w = sum(col_widths)
    total_h = row_height * len(rows)
    # Outer and inner horizontal lines
    for r in range(len(rows) + 1):
        y = y0 + r * row_height
        page.draw_line(fitz.Point(x0, y), fitz.Point(x0 + total_w, y), color=(0, 0, 0), width=0.8)
    # Vertical lines
    cx = x0
    for w in col_widths:
        page.draw_line(fitz.Point(cx, y0), fitz.Point(cx, y0 + total_h), color=(0, 0, 0), width=0.8)
        cx += w
    page.draw_line(fitz.Point(x0 + total_w, y0), fitz.Point(x0 + total_w, y0 + total_h), color=(0, 0, 0), width=0.8)

    # Fill text
    for r_idx, row in enumerate(rows):
        cx = x0
        font = "hebo" if r_idx < header_rows else "helv"
        for c_idx, cell in enumerate(row):
            if cell:
                page.insert_text(fitz.Point(cx + 5, y0 + r_idx * row_height + row_height * 0.70), cell, fontsize=9.0, fontname=font)
            cx += col_widths[c_idx]
    return y0 + total_h


def build_two_column_paper_pdf(out_path: Path) -> Path:
    """Build a realistic 2-page two-column academic paper PDF exercising all core layout & structural features."""
    import fitz  # type: ignore

    doc = fitz.open()
    png_bytes = _make_minimal_png_bytes(180, 90, (205, 220, 238))

    # ==================== PAGE 1 ====================
    p1 = doc.new_page(width=612, height=792)
    # Running header & offset printed page number (101)
    p1.insert_text(fitz.Point(54, 28), "Journal of Experimental Computing | Vol. 14 (2026)", fontsize=8.0, fontname="helv")
    p1.insert_text(fitz.Point(540, 28), "101", fontsize=8.0, fontname="helv")
    p1.insert_text(fitz.Point(54, 772), "Copyright 2026 Example Academic Press", fontsize=8.0, fontname="helv")

    # Full-width spanning title, authors, affiliation, abstract
    p1.insert_text(fitz.Point(54, 72), "Layout-Aware Structural Parsing of Multi-Column Scientific PDFs", fontsize=15.5, fontname="hebo")
    p1.insert_text(fitz.Point(54, 94), "Alice Chen, Bob Martinez, and Carol Zhang", fontsize=10.5, fontname="helv")
    p1.insert_text(fitz.Point(54, 110), "Department of Computational Science, Example University", fontsize=9.0, fontname="heit")
    p1.insert_textbox(
        fitz.Rect(54, 124, 558, 174),
        "Abstract: Scientific literature in PDF format frequently employs two-column layouts, complex tables, and mathematical notation. "
        "We present a deterministic layout-aware parser that reconstructs reading order and retains page-level provenance.",
        fontsize=9.5,
        fontname="helv",
    )

    # Left column (x = 54..285)
    p1.insert_text(fitz.Point(54, 198), "1 Introduction", fontsize=12.0, fontname="hebo")
    p1.insert_textbox(
        fitz.Rect(54, 208, 285, 360),
        "Naive text extraction reads across columns horizontally, which causes severe interleav-\n"
        "ing errors and breaks self-\nconsistent terminology across scientific prose [1].\n\n"
        "By separating running headers and detecting vertical gutters first, the parser preserves each paragraph in",
        fontsize=9.8,
        fontname="helv",
    )

    # Right column (x = 320..558) - starts by continuing the incomplete sentence from left column!
    p1.insert_textbox(
        fitz.Rect(320, 192, 558, 250),
        "true reading order without merging unrelated column lines [2].",
        fontsize=9.8,
        fontname="helv",
    )
    p1.insert_text(fitz.Point(320, 268), "1.1 Mathematical Formulation", fontsize=11.0, fontname="hebo")
    p1.insert_textbox(
        fitz.Rect(320, 278, 558, 322),
        "The energy residual combines quadratic and linear terms as defined in Eq. (1):",
        fontsize=9.8,
        fontname="helv",
    )
    # Display equation with Symbol font Greek (D -> Δ, a -> α, b -> β) and baseline-shifted super/subscripts!
    eq_y = 342.0
    p1.insert_text(fitz.Point(328, eq_y), "D", fontsize=10.5, fontname="symb")
    p1.insert_text(fitz.Point(336, eq_y), "E = ", fontsize=10.5, fontname="helv")
    p1.insert_text(fitz.Point(356, eq_y), "a", fontsize=10.5, fontname="symb")
    p1.insert_text(fitz.Point(363, eq_y), "x", fontsize=10.5, fontname="heit")
    p1.insert_text(fitz.Point(369, eq_y - 4.5), "2", fontsize=7.0, fontname="helv")  # superscript
    p1.insert_text(fitz.Point(376, eq_y), " + ", fontsize=10.5, fontname="helv")
    p1.insert_text(fitz.Point(390, eq_y), "b", fontsize=10.5, fontname="symb")
    p1.insert_text(fitz.Point(397, eq_y), "y", fontsize=10.5, fontname="heit")
    p1.insert_text(fitz.Point(403, eq_y + 3.5), "1", fontsize=7.0, fontname="helv")  # subscript
    p1.insert_text(fitz.Point(525, eq_y), "(1)", fontsize=10.5, fontname="helv")

    # Spanning Table 1 caption + vector-ruled table at lower half of Page 1
    p1.insert_text(fitz.Point(54, 495), "Table 1: Benchmark accuracy across synthetic layout configurations.", fontsize=9.5, fontname="hebo")
    _draw_vector_table(
        p1,
        x0=54,
        y0=505,
        col_widths=[200, 150, 154],
        row_height=22,
        rows=[
            ["Parser Configuration", "Reading Order F1", "Table Cell Acc"],
            ["Naive Sequential Dump", "0.61", "0.42"],
            ["Layout-Aware XY-Cut", "0.98", "0.95"],
        ],
        header_rows=1,
    )

    # Bottom footnote with horizontal separator rule
    p1.draw_line(fitz.Point(54, 706), fitz.Point(210, 706), color=(0, 0, 0), width=0.6)
    p1.insert_text(fitz.Point(54, 720), "* Corresponding author: alice.chen@example.edu", fontsize=8.0, fontname="helv")

    # ==================== PAGE 2 ====================
    p2 = doc.new_page(width=612, height=792)
    p2.insert_text(fitz.Point(54, 28), "Journal of Experimental Computing | Vol. 14 (2026)", fontsize=8.0, fontname="helv")
    p2.insert_text(fitz.Point(540, 28), "102", fontsize=8.0, fontname="helv")
    p2.insert_text(fitz.Point(54, 772), "Copyright 2026 Example Academic Press", fontsize=8.0, fontname="helv")

    # Cross-page continuation of Table 1!
    p2.insert_text(fitz.Point(54, 74), "Table 1 (continued): Extended stress-test configurations.", fontsize=9.5, fontname="hebo")
    _draw_vector_table(
        p2,
        x0=54,
        y0=84,
        col_widths=[200, 150, 154],
        row_height=22,
        rows=[
            ["Parser Configuration", "Reading Order F1", "Table Cell Acc"],
            ["Hybrid OCR Cascade", "0.94", "0.91"],
        ],
        header_rows=1,
    )

    # Section 2 in left column + Figure 1 + References
    p2.insert_text(fitz.Point(54, 195), "2 Results and Discussion", fontsize=12.0, fontname="hebo")
    p2.insert_textbox(
        fitz.Rect(54, 206, 285, 290),
        "As summarized in Table 1, gutter-guided reading order eliminates cross-column sentence corruption across all tested documents.",
        fontsize=9.8,
        fontname="helv",
    )
    p2.insert_image(fitz.Rect(54, 300, 285, 390), stream=png_bytes)
    p2.insert_textbox(
        fitz.Rect(54, 396, 285, 442),
        "Fig. 1: Reading-order fidelity on (a) single-column and (b) two-column academic pages.",
        fontsize=9.0,
        fontname="helv",
    )

    # References in right column
    p2.insert_text(fitz.Point(320, 195), "References", fontsize=12.0, fontname="hebo")
    p2.insert_textbox(
        fitz.Rect(320, 208, 558, 360),
        "[1] J. Doe and A. Smith. Reading order reconstruction for two-column scientific PDFs. J. Doc. Anal., 2024. doi: 10.1000/j.doc.2024.001\n"
        "[2] M. Lin. Complex academic table structure recovery. Proc. DocEng, 2025.",
        fontsize=9.0,
        fontname="helv",
    )

    doc.save(str(out_path))
    doc.close()
    return out_path


def build_garbled_and_image_table_pdf(out_path: Path) -> Path:
    """Build a PDF with CID-garbled glyphs, degraded equation symbols, and an image-only table."""
    import fitz  # type: ignore

    doc = fitz.open()
    p1 = doc.new_page(width=612, height=792)
    p1.insert_text(fitz.Point(54, 70), "Corrupted Font and Image-Only Table Test", fontsize=14.0, fontname="hebo")
    p1.insert_textbox(
        fitz.Rect(54, 96, 558, 165),
        "1 Method\n\n"
        "Legacy Type3 subsets often emit raw tokens like (cid:104)(cid:105)(cid:106)(cid:107) and unmapped symbols (cid:201) when ToUnicode tables are absent.",
        fontsize=10.0,
        fontname="helv",
    )
    p1.insert_text(fitz.Point(72, 190), "F(x) = (cid:310) + (cid:311) * x    (2)", fontsize=10.5, fontname="helv")

    # Image-only table: Table caption directly above a raster PNG with no vector text cells
    p1.insert_text(fitz.Point(54, 250), "Table 2: Thermal conductivity measured as a rasterized image.", fontsize=9.5, fontname="hebo")
    img_bytes = _make_minimal_png_bytes(300, 120, (235, 235, 235))
    p1.insert_image(fitz.Rect(54, 262, 460, 390), stream=img_bytes)

    doc.save(str(out_path))
    doc.close()
    return out_path


def build_scanned_pdf(out_path: Path) -> Path:
    """Build a 1-page scanned PDF containing only a large raster image and zero text layer."""
    import fitz  # type: ignore

    doc = fitz.open()
    p1 = doc.new_page(width=612, height=792)
    img_bytes = _make_minimal_png_bytes(400, 560, (245, 245, 242))
    p1.insert_image(fitz.Rect(30, 30, 582, 762), stream=img_bytes)
    doc.save(str(out_path))
    doc.close()
    return out_path


def build_encrypted_pdf(out_path: Path) -> Path:
    """Build a password-protected encrypted PDF."""
    import fitz  # type: ignore

    doc = fitz.open()
    p1 = doc.new_page(width=612, height=792)
    p1.insert_text(fitz.Point(72, 100), "Confidential locked document.", fontsize=12.0, fontname="helv")
    doc.save(
        str(out_path),
        encryption=fitz.PDF_ENCRYPT_AES_256,
        user_pw="locked_test_pw",
        owner_pw="owner_test_pw",
    )
    doc.close()
    return out_path
