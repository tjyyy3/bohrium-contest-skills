#!/usr/bin/env python3
"""Deterministic layout, contrast, media, numeric-grounding, and page-diff auditor for PPTX."""
import sys

sys.dont_write_bytecode = True

import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ooxml_pptx import EMU_PER_INCH, EMU_PER_PT, inspect_pptx

NUM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")


def _hex_to_rgb(hex_str: str) -> Optional[Tuple[int, int, int]]:
    h = (hex_str or "").strip().lstrip("#")
    if len(h) != 6:
        return None
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return None


def _rel_luminance(rgb: Tuple[int, int, int]) -> float:
    def chan(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def contrast_ratio(hex1: str, hex2: str) -> Optional[float]:
    rgb1 = _hex_to_rgb(hex1)
    rgb2 = _hex_to_rgb(hex2)
    if not rgb1 or not rgb2:
        return None
    l1 = _rel_luminance(rgb1)
    l2 = _rel_luminance(rgb2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _estimate_text_height_emu(text: str, box_w_emu: int, font_size_pt: float) -> int:
    if not text.strip() or box_w_emu <= 0:
        return 0
    usable_w_pt = max(12.0, (box_w_emu - 182880) / EMU_PER_PT)
    lines = 0
    for para in text.splitlines():
        if not para.strip():
            lines += 1
            continue
        est_w_pt = 0.0
        for ch in para:
            est_w_pt += font_size_pt * (1.02 if ord(ch) > 127 else 0.56)
        lines += max(1, math.ceil(est_w_pt / usable_w_pt))
    line_h_emu = int(round(font_size_pt * 1.32 * EMU_PER_PT))
    return lines * line_h_emu + 91440


def _bbox_overlap_area(a: List[int], b: List[int]) -> int:
    ax1, ay1, ax2, ay2 = a[0], a[1], a[0] + a[2], a[1] + a[3]
    bx1, by1, bx2, by2 = b[0], b[1], b[0] + b[2], b[1] + b[3]
    ix = max(0, min(ax2, bx2) - max(ax1, bx1))
    iy = max(0, min(ay2, by2) - max(ay1, by1))
    return ix * iy


def audit_pptx_deck(
    pptx_path: Path,
    fact_index: Optional[Dict[str, Any]] = None,
    target_slide_count: Optional[int] = None,
    baseline_snapshot: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run geometry, overflow, overlap, contrast, image aspect, notes, and numeric grounding checks."""
    info = inspect_pptx(pptx_path)
    sw = info["slide_size_emu"]["cx"]
    sh = info["slide_size_emu"]["cy"]

    issues: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if target_slide_count is not None:
        try:
            tgt = int(target_slide_count)
            if info["slide_count"] != tgt:
                issues.append({
                    "type": "slide_count_mismatch",
                    "severity": "error",
                    "expected": tgt,
                    "actual": info["slide_count"],
                    "message": f"Expected {tgt} slides, got {info['slide_count']}",
                })
        except (TypeError, ValueError):
            pass

    known_numbers = set()
    if fact_index:
        for tok in fact_index.get("numbers") or []:
            m = NUM_TOKEN_RE.match(str(tok))
            if m:
                known_numbers.add(m.group(1))
    if baseline_snapshot:
        for sl in baseline_snapshot.get("slides") or []:
            for sh_item in sl.get("shapes") or []:
                for m in NUM_TOKEN_RE.finditer(sh_item.get("text", "")):
                    known_numbers.add(m.group(1))

    slides_without_notes: List[int] = []
    ungrounded_numbers: List[Dict[str, Any]] = []

    for sl in info["slides"]:
        sidx = sl["slide_index"]
        if not str(sl.get("notes", "") or "").strip():
            slides_without_notes.append(sidx)

        content_boxes: List[Tuple[str, List[int]]] = []
        for shp in sl["shapes"]:
            sname = shp.get("name") or shp.get("kind") or "shape"
            bbox = shp.get("bbox_emu")
            if bbox:
                x, y, cx, cy = bbox
                # Boundary / clipping check (allow 2pt tolerance)
                tol = 2 * EMU_PER_PT
                if x < -tol or y < -tol or x + cx > sw + tol or y + cy > sh + tol:
                    issues.append({
                        "type": "out_of_bounds",
                        "severity": "error",
                        "slide_index": sidx,
                        "shape": sname,
                        "bbox_in": [round(v / EMU_PER_INCH, 3) for v in bbox],
                        "message": f"Slide {sidx} '{sname}' extends outside slide canvas",
                    })
                # Ignore background / thin accent bars / footer / sldNum in overlap checks
                is_chrome = (
                    shp.get("ph_type") in ("ftr", "sldNum", "dt")
                    or (cx > sw * 0.9 and cy < sh * 0.08)
                    or (cx >= sw * 0.98 and cy >= sh * 0.98)
                )
                if not is_chrome and cx > 0 and cy > 0:
                    content_boxes.append((sname, bbox))

            if shp.get("kind") in ("shape", "placeholder"):
                txt = shp.get("text", "")
                if txt.strip():
                    fsz = min(shp["font_sizes_pt"]) if shp.get("font_sizes_pt") else 16.0
                    if fsz < 9.5 and shp.get("ph_type") not in ("ftr", "sldNum", "dt"):
                        warnings.append({
                            "type": "small_font",
                            "severity": "warning",
                            "slide_index": sidx,
                            "shape": sname,
                            "font_size_pt": fsz,
                            "message": f"Slide {sidx} '{sname}' has small font ({fsz} pt)",
                        })
                    if bbox:
                        est_h = _estimate_text_height_emu(txt, bbox[2], fsz)
                        if est_h > bbox[3] * 1.15:
                            issues.append({
                                "type": "text_overflow",
                                "severity": "error",
                                "slide_index": sidx,
                                "shape": sname,
                                "estimated_height_in": round(est_h / EMU_PER_INCH, 2),
                                "box_height_in": round(bbox[3] / EMU_PER_INCH, 2),
                                "message": f"Slide {sidx} '{sname}' text likely overflows bounding box",
                            })
                    # Wall of text density check
                    paras = [p for p in shp.get("paragraphs", []) if p.get("text", "").strip()]
                    words = len(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", txt))
                    if len(paras) > 7 or words > 95:
                        warnings.append({
                            "type": "dense_text",
                            "severity": "warning",
                            "slide_index": sidx,
                            "shape": sname,
                            "paragraphs": len(paras),
                            "tokens": words,
                            "message": f"Slide {sidx} '{sname}' may be overly dense ({len(paras)} lines, {words} tokens)",
                        })
                    # Contrast check
                    bg_hex = shp.get("fill_hex") or sl.get("bg_hex") or "FFFFFF"
                    for t_clr in shp.get("text_colors") or []:
                        cr = contrast_ratio(t_clr, bg_hex)
                        min_cr = 3.0 if fsz >= 18.0 else 4.5
                        if cr is not None and cr < min_cr:
                            issues.append({
                                "type": "low_contrast",
                                "severity": "error",
                                "slide_index": sidx,
                                "shape": sname,
                                "contrast_ratio": round(cr, 2),
                                "fg": t_clr,
                                "bg": bg_hex,
                                "message": f"Slide {sidx} '{sname}' contrast {cr:.2f} < {min_cr} ({t_clr} on {bg_hex})",
                            })
                    # Numeric grounding check (skip slideNum)
                    if fact_index is not None and shp.get("ph_type") != "sldNum":
                        for m in NUM_TOKEN_RE.finditer(txt):
                            num_s = m.group(1)
                            if num_s == str(sidx):
                                continue
                            if known_numbers and num_s not in known_numbers:
                                # Allow small integers 1..12 (e.g. step numbers) unless decimal
                                if "." in num_s or abs(float(num_s)) > 12:
                                    ungrounded_numbers.append({"slide_index": sidx, "shape": sname, "number": num_s})

            elif shp.get("kind") == "picture":
                if not shp.get("media_bytes"):
                    issues.append({
                        "type": "missing_or_empty_image",
                        "severity": "error",
                        "slide_index": sidx,
                        "shape": sname,
                        "message": f"Slide {sidx} '{sname}' has empty/missing media part",
                    })
                elif bbox and shp.get("pixel_size"):
                    pw, ph_px = shp["pixel_size"]
                    if pw > 0 and ph_px > 0 and bbox[2] > 0 and bbox[3] > 0:
                        box_ar = bbox[2] / bbox[3]
                        img_ar = pw / ph_px
                        ratio_diff = abs(box_ar - img_ar) / max(box_ar, img_ar)
                        if ratio_diff > 0.25:
                            issues.append({
                                "type": "aspect_distortion",
                                "severity": "error",
                                "slide_index": sidx,
                                "shape": sname,
                                "box_aspect": round(box_ar, 3),
                                "image_aspect": round(img_ar, 3),
                                "message": f"Slide {sidx} '{sname}' aspect ratio distorted by {ratio_diff:.0%}",
                            })

        # Pairwise overlap check on slide
        for i in range(len(content_boxes)):
            n1, b1 = content_boxes[i]
            area1 = b1[2] * b1[3]
            for j in range(i + 1, len(content_boxes)):
                n2, b2 = content_boxes[j]
                area2 = b2[2] * b2[3]
                inter = _bbox_overlap_area(b1, b2)
                if inter > 0 and inter > 0.08 * min(area1, area2):
                    issues.append({
                        "type": "shape_overlap",
                        "severity": "error",
                        "slide_index": sidx,
                        "shapes": [n1, n2],
                        "overlap_ratio": round(inter / min(area1, area2), 3),
                        "message": f"Slide {sidx} shapes '{n1}' and '{n2}' overlap ({inter / min(area1, area2):.0%})",
                    })

    if slides_without_notes:
        warnings.append({
            "type": "missing_speaker_notes",
            "severity": "warning",
            "slides": slides_without_notes,
            "message": f"Slides without speaker notes: {slides_without_notes}",
        })
    if ungrounded_numbers:
        warnings.append({
            "type": "ungrounded_numbers",
            "severity": "warning",
            "items": ungrounded_numbers[:20],
            "message": f"Found {len(ungrounded_numbers)} numbers not verbatim in indexed materials (verify if derived/rounded)",
        })

    return {
        "slide_count": info["slide_count"],
        "layout_names_used": [s.get("layout_name", "") for s in info["slides"]],
        "passed": len(issues) == 0,
        "error_count": len(issues),
        "warning_count": len(warnings),
        "issues": issues,
        "warnings": warnings,
    }


def compute_deck_diff(before: Optional[Dict[str, Any]], after: Dict[str, Any]) -> Dict[str, Any]:
    """Compute slide-by-slide diff between baseline snapshot and final PPTX."""
    if not before:
        return {
            "baseline_present": False,
            "slides": [
                {"slide_index": s["slide_index"], "status": "created", "layout": s.get("layout_name", "")}
                for s in after.get("slides", [])
            ],
        }
    before_slides = before.get("slides", [])
    after_slides = after.get("slides", [])
    diffs: List[Dict[str, Any]] = []
    max_n = max(len(before_slides), len(after_slides))
    for i in range(max_n):
        b_sl = before_slides[i] if i < len(before_slides) else None
        a_sl = after_slides[i] if i < len(after_slides) else None
        if b_sl is None and a_sl is not None:
            diffs.append({"slide_index": a_sl["slide_index"], "status": "added", "layout": a_sl.get("layout_name", "")})
        elif a_sl is None and b_sl is not None:
            diffs.append({"slide_index": b_sl["slide_index"], "status": "removed", "layout": b_sl.get("layout_name", "")})
        elif b_sl is not None and a_sl is not None:
            b_texts = [sh.get("text", "") for sh in b_sl.get("shapes", []) if sh.get("text")]
            a_texts = [sh.get("text", "") for sh in a_sl.get("shapes", []) if sh.get("text")]
            b_pics = len([sh for sh in b_sl.get("shapes", []) if sh.get("kind") == "picture"])
            a_pics = len([sh for sh in a_sl.get("shapes", []) if sh.get("kind") == "picture"])
            changed = (b_texts != a_texts) or (b_pics != a_pics) or (b_sl.get("notes", "") != a_sl.get("notes", ""))
            diffs.append({
                "slide_index": a_sl["slide_index"],
                "status": "modified" if changed else "unchanged",
                "notes_changed": b_sl.get("notes", "") != a_sl.get("notes", ""),
                "text_changed": b_texts != a_texts,
                "pictures_before": b_pics,
                "pictures_after": a_pics,
            })
    return {
        "baseline_present": True,
        "before_slide_count": len(before_slides),
        "after_slide_count": len(after_slides),
        "slides": diffs,
    }
