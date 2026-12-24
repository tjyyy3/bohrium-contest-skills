#!/usr/bin/env python3
"""Dual-engine (python-pptx + pure-stdlib OOXML) PPTX inspector, builder, and auditor."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import io
import math
import posixpath
import re
import shutil
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    EMU_PER_INCH,
    EMU_PER_PT,
    contrast_ratio,
    get_image_dimensions,
    has_cjk,
)

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
}

for _prefix, _uri in NS.items():
    if _prefix in ("a", "r", "p"):
        ET.register_namespace(_prefix, _uri)

REL_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
REL_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
REL_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
REL_NOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
REL_NOTES_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster"

CT_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
CT_NOTES = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
CT_NOTES_MASTER = "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"
CT_PRES = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
CT_MASTER = "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"
CT_LAYOUT = "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"
CT_THEME = "application/vnd.openxmlformats-officedocument.theme+xml"


def _tag(ns_key: str, local: str) -> str:
    return f"{{{NS[ns_key]}}}{local}"


def _rels_path_for(part_path: str) -> str:
    p = part_path.lstrip("/")
    d, f = posixpath.split(p)
    return f"{d}/_rels/{f}.rels" if d else f"_rels/{f}.rels"


def _resolve_target(base_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    base_dir = posixpath.dirname(base_part.lstrip("/"))
    return posixpath.normpath(posixpath.join(base_dir, target)).replace("\\", "/")


def _read_rels(zf: zipfile.ZipFile, part_path: str) -> dict[str, dict[str, str]]:
    rp = _rels_path_for(part_path)
    if rp not in zf.namelist():
        return {}
    root = ET.fromstring(zf.read(rp))
    out: dict[str, dict[str, str]] = {}
    for rel in root.findall(_tag("rel", "Relationship")):
        rid = rel.attrib.get("Id", "")
        rtype = rel.attrib.get("Type", "")
        target = rel.attrib.get("Target", "")
        tmode = rel.attrib.get("TargetMode", "")
        out[rid] = {
            "id": rid,
            "type": rtype,
            "target": target,
            "target_mode": tmode,
            "resolved": "" if tmode == "External" else _resolve_target(part_path, target),
        }
    return out


def _guess_aspect_label(w_emu: int, h_emu: int) -> str:
    if h_emu <= 0:
        return "unknown"
    ratio = w_emu / h_emu
    if abs(ratio - 16.0 / 9.0) < 0.03:
        return "16:9"
    if abs(ratio - 16.0 / 10.0) < 0.03:
        return "16:10"
    if abs(ratio - 4.0 / 3.0) < 0.03:
        return "4:3"
    return f"{round(ratio, 2)}:1"


def _guess_layout_role(name: str, placeholders: list[dict[str, Any]]) -> str:
    low = name.lower()
    types = {p.get("type", "") for p in placeholders}
    if "ctrTitle" in types or any(k in low for k in ("title slide", "cover", "封面", "标题幻灯片")):
        return "cover"
    if any(k in low for k in ("section", "章节", "过渡", "节标题")):
        return "section"
    if any(k in low for k in ("thank", "closing", "ending", "致谢", "结束")):
        return "closing"
    if "pic" in types or any(k in low for k in ("picture", "image", "caption", "图", "图文")):
        return "picture_with_caption"
    body_cnt = sum(1 for p in placeholders if p.get("type") in ("body", "obj", "tbl", "chart", "dgm"))
    if body_cnt >= 2 or any(k in low for k in ("two content", "comparison", "two column", "两栏", "对比", "并列")):
        return "two_column"
    if any(k in low for k in ("title only", "仅标题")):
        return "title_only"
    if any(k in low for k in ("blank", "空白")):
        return "blank"
    if "title" in types and body_cnt >= 1:
        return "title_and_content"
    return "title_and_content"


def _extract_xfrm_inches(sp_el: ET.Element) -> dict[str, float] | None:
    sp_pr = sp_el.find(_tag("p", "spPr"))
    if sp_pr is None:
        sp_pr = sp_el.find(_tag("p", "grpSpPr"))
    xfrm = sp_pr.find(_tag("a", "xfrm")) if sp_pr is not None else None
    if xfrm is None:
        xfrm = sp_el.find(_tag("p", "xfrm"))
    if xfrm is None:
        return None
    off = xfrm.find(_tag("a", "off"))
    ext = xfrm.find(_tag("a", "ext"))
    if off is None or ext is None:
        return None
    try:
        x = int(off.attrib.get("x", "0")) / EMU_PER_INCH
        y = int(off.attrib.get("y", "0")) / EMU_PER_INCH
        w = int(ext.attrib.get("cx", "0")) / EMU_PER_INCH
        h = int(ext.attrib.get("cy", "0")) / EMU_PER_INCH
        return {"x": round(x, 3), "y": round(y, 3), "w": round(w, 3), "h": round(h, 3)}
    except ValueError:
        return None


def _extract_placeholder_info(sp_el: ET.Element) -> dict[str, Any] | None:
    nv = sp_el.find(_tag("p", "nvSpPr"))
    if nv is None:
        return None
    nv_pr = nv.find(_tag("p", "nvPr"))
    ph = nv_pr.find(_tag("p", "ph")) if nv_pr is not None else None
    if ph is None:
        return None
    c_nv = nv.find(_tag("p", "cNvPr"))
    name = c_nv.attrib.get("name", "") if c_nv is not None else ""
    ph_type = ph.attrib.get("type", "obj")
    idx = ph.attrib.get("idx", "0")
    box = _extract_xfrm_inches(sp_el)

    # Check default font size in lstStyle if present
    font_pt = None
    tx_body = sp_el.find(_tag("p", "txBody"))
    if tx_body is not None:
        lst_style = tx_body.find(_tag("a", "lstStyle"))
        if lst_style is not None:
            for lvl in ("lvl1pPr", "defPPr"):
                ppr = lst_style.find(_tag("a", lvl))
                if ppr is not None:
                    dr = ppr.find(_tag("a", "defRPr"))
                    if dr is not None and dr.attrib.get("sz"):
                        try:
                            font_pt = round(int(dr.attrib["sz"]) / 100.0, 1)
                            break
                        except ValueError:
                            pass

    return {
        "idx": str(idx),
        "type": ph_type,
        "name": name,
        "box": box,
        "default_font_pt": font_pt,
    }


def _extract_color_hex(el: ET.Element | None) -> str | None:
    if el is None:
        return None
    srgb = el.find(f".//{_tag('a', 'srgbClr')}")
    if srgb is not None and srgb.attrib.get("val"):
        return "#" + srgb.attrib["val"].upper()
    sys_clr = el.find(f".//{_tag('a', 'sysClr')}")
    if sys_clr is not None and sys_clr.attrib.get("lastClr"):
        return "#" + sys_clr.attrib["lastClr"].upper()
    return None


def _estimate_text_overflow(text: str, box: dict[str, float] | None, font_pt: float) -> dict[str, Any]:
    if not text.strip() or not box or box.get("w", 0) <= 0 or box.get("h", 0) <= 0:
        return {"overflow_risk": False, "estimated_lines": 0, "capacity_lines": 0}
    w_pt = box["w"] * 72.0 * 0.92
    h_pt = box["h"] * 72.0 * 0.92
    eff_pt = max(8.0, font_pt)
    lines = 0
    for para in text.splitlines() or [""]:
        if not para.strip():
            lines += 1
            continue
        line_units = 0.0
        for ch in para:
            line_units += 1.02 if ord(ch) > 127 else 0.54
        para_w_pt = line_units * eff_pt
        lines += max(1, math.ceil(para_w_pt / max(24.0, w_pt)))
    line_height_pt = eff_pt * 1.32
    capacity = max(1, int(math.floor(h_pt / line_height_pt)))
    return {
        "overflow_risk": lines > capacity,
        "estimated_lines": lines,
        "capacity_lines": capacity,
    }


def inspect_pptx(pptx_path: Path, extract_media_dir: Path | None = None) -> dict[str, Any]:
    """Inspect any PPTX file using pure stdlib OOXML parsing (zero external dependencies)."""
    if not pptx_path.exists():
        return {"valid": False, "error": f"Missing PPTX file: {pptx_path}"}
    try:
        zf = zipfile.ZipFile(pptx_path, "r")
    except Exception as exc:
        return {"valid": False, "error": f"Invalid PPTX ZIP archive: {exc}"}

    with zf:
        names = set(zf.namelist())
        if "ppt/presentation.xml" not in names or "[Content_Types].xml" not in names:
            return {"valid": False, "error": "Missing required OOXML parts (presentation.xml or [Content_Types].xml)"}

        pres_root = ET.fromstring(zf.read("ppt/presentation.xml"))
        pres_rels = _read_rels(zf, "ppt/presentation.xml")

        sld_sz = pres_root.find(_tag("p", "sldSz"))
        w_emu = int(sld_sz.attrib.get("cx", str(int(13.333 * EMU_PER_INCH)))) if sld_sz is not None else int(13.333 * EMU_PER_INCH)
        h_emu = int(sld_sz.attrib.get("cy", str(int(7.5 * EMU_PER_INCH)))) if sld_sz is not None else int(7.5 * EMU_PER_INCH)

        # Themes
        themes: list[dict[str, Any]] = []
        for tname in sorted(n for n in names if re.match(r"^ppt/theme/theme\d+\.xml$", n)):
            troot = ET.fromstring(zf.read(tname))
            colors: dict[str, str] = {}
            clr_scheme = troot.find(f".//{_tag('a', 'clrScheme')}")
            if clr_scheme is not None:
                for child in clr_scheme:
                    cname = child.tag.split("}")[-1]
                    hx = _extract_color_hex(child)
                    if hx:
                        colors[cname] = hx
            fonts: dict[str, dict[str, str]] = {"major": {}, "minor": {}}
            fnt_scheme = troot.find(f".//{_tag('a', 'fontScheme')}")
            if fnt_scheme is not None:
                for kind, tag_name in (("major", "majorFont"), ("minor", "minorFont")):
                    node = fnt_scheme.find(_tag("a", tag_name))
                    if node is not None:
                        lat = node.find(_tag("a", "latin"))
                        ea = node.find(_tag("a", "ea"))
                        if lat is not None and lat.attrib.get("typeface"):
                            fonts[kind]["latin"] = lat.attrib["typeface"]
                        if ea is not None and ea.attrib.get("typeface"):
                            fonts[kind]["ea"] = ea.attrib["typeface"]
            themes.append({"part": tname, "colors": colors, "fonts": fonts})

        # Masters & layouts
        masters: dict[str, dict[str, Any]] = {}
        layouts: dict[str, dict[str, Any]] = {}
        ordered_layouts: list[dict[str, Any]] = []

        master_parts = sorted(n for n in names if re.match(r"^ppt/slideMasters/slideMaster\d+\.xml$", n))
        for mpart in master_parts:
            mroot = ET.fromstring(zf.read(mpart))
            mrels = _read_rels(zf, mpart)
            master_theme = None
            layout_targets: list[str] = []
            for rinfo in mrels.values():
                if rinfo["type"] == REL_THEME:
                    master_theme = rinfo["resolved"]
                elif rinfo["type"] == REL_LAYOUT and rinfo["resolved"] in names:
                    layout_targets.append(rinfo["resolved"])

            # Respect sldLayoutIdLst ordering if present
            sld_layout_id_lst = mroot.find(_tag("p", "sldLayoutIdLst"))
            ordered_m_layouts: list[str] = []
            if sld_layout_id_lst is not None:
                for lid in sld_layout_id_lst.findall(_tag("p", "sldLayoutId")):
                    rid = lid.attrib.get(_tag("r", "id"), "")
                    if rid in mrels and mrels[rid]["resolved"] in names:
                        ordered_m_layouts.append(mrels[rid]["resolved"])
            for lt in layout_targets:
                if lt not in ordered_m_layouts:
                    ordered_m_layouts.append(lt)

            # Extract master default title/body sizes
            tx_styles = mroot.find(_tag("p", "txStyles"))
            master_title_pt = None
            master_body_pt = None
            if tx_styles is not None:
                for sty_name, target_key in (("titleStyle", "title"), ("bodyStyle", "body")):
                    sty = tx_styles.find(_tag("p", sty_name))
                    if sty is not None:
                        ppr = sty.find(_tag("a", "lvl1pPr"))
                        dr = ppr.find(_tag("a", "defRPr")) if ppr is not None else None
                        if dr is not None and dr.attrib.get("sz"):
                            try:
                                val = round(int(dr.attrib["sz"]) / 100.0, 1)
                                if target_key == "title":
                                    master_title_pt = val
                                else:
                                    master_body_pt = val
                            except ValueError:
                                pass

            masters[mpart] = {
                "part": mpart,
                "theme": master_theme,
                "layout_parts": ordered_m_layouts,
                "title_pt": master_title_pt,
                "body_pt": master_body_pt,
            }

        # Collect all layouts (master-linked first, then any unlinked)
        seen_layouts: set[str] = set()
        all_layout_parts: list[tuple[str, str | None]] = []
        for mpart, minfo in masters.items():
            for lpart in minfo["layout_parts"]:
                if lpart not in seen_layouts:
                    seen_layouts.add(lpart)
                    all_layout_parts.append((lpart, mpart))
        for lpart in sorted(n for n in names if re.match(r"^ppt/slideLayouts/slideLayout\d+\.xml$", n)):
            if lpart not in seen_layouts:
                seen_layouts.add(lpart)
                all_layout_parts.append((lpart, None))

        for idx, (lpart, mpart) in enumerate(all_layout_parts):
            lroot = ET.fromstring(zf.read(lpart))
            c_sld = lroot.find(_tag("p", "cSld"))
            lname = c_sld.attrib.get("name", Path(lpart).stem) if c_sld is not None else Path(lpart).stem
            sp_tree = c_sld.find(_tag("p", "spTree")) if c_sld is not None else None
            phs: list[dict[str, Any]] = []
            if sp_tree is not None:
                for sp in sp_tree.findall(_tag("p", "sp")):
                    phi = _extract_placeholder_info(sp)
                    if phi:
                        phs.append(phi)
            role = _guess_layout_role(lname, phs)
            linfo = {
                "index": idx,
                "part": lpart,
                "master": mpart,
                "name": lname,
                "role": role,
                "placeholders": phs,
            }
            layouts[lpart] = linfo
            ordered_layouts.append(linfo)

        # Slides
        slide_entries: list[str] = []
        sld_id_lst = pres_root.find(_tag("p", "sldIdLst"))
        if sld_id_lst is not None:
            for sid in sld_id_lst.findall(_tag("p", "sldId")):
                rid = sid.attrib.get(_tag("r", "id"), "")
                if rid in pres_rels and pres_rels[rid]["resolved"] in names:
                    slide_entries.append(pres_rels[rid]["resolved"])

        slides: list[dict[str, Any]] = []
        broken_rels: list[str] = []
        media_index = 0
        if extract_media_dir is not None:
            extract_media_dir.mkdir(parents=True, exist_ok=True)

        for s_idx, spart in enumerate(slide_entries, start=1):
            sroot = ET.fromstring(zf.read(spart))
            srels = _read_rels(zf, spart)

            layout_part = None
            notes_part = None
            for rid, rinfo in srels.items():
                if rinfo["target_mode"] == "External":
                    continue
                resolved = rinfo["resolved"]
                if resolved and resolved not in names:
                    broken_rels.append(f"{spart}:{rid}->{resolved}")
                    continue
                if rinfo["type"] == REL_LAYOUT:
                    layout_part = resolved
                elif rinfo["type"] == REL_NOTES:
                    notes_part = resolved

            layout_info = layouts.get(layout_part or "", {})
            layout_ph_by_key: dict[tuple[str, str], dict[str, Any]] = {}
            layout_ph_by_type: dict[str, dict[str, Any]] = {}
            for ph in layout_info.get("placeholders", []):
                layout_ph_by_key[(ph["type"], ph["idx"])] = ph
                layout_ph_by_type.setdefault(ph["type"], ph)

            c_sld = sroot.find(_tag("p", "cSld"))
            sp_tree = c_sld.find(_tag("p", "spTree")) if c_sld is not None else None

            title_text = ""
            body_texts: list[str] = []
            shapes_info: list[dict[str, Any]] = []
            images_info: list[dict[str, Any]] = []
            tables_info: list[dict[str, Any]] = []
            font_families: set[str] = set()
            font_sizes: list[float] = []
            placeholder_used_count = 0
            overflow_shapes = 0
            out_of_bounds_shapes = 0
            has_footer_or_number = False
            slide_w_in = round(w_emu / EMU_PER_INCH, 3)
            slide_h_in = round(h_emu / EMU_PER_INCH, 3)

            if sp_tree is not None:
                for sp in sp_tree.findall(_tag("p", "sp")):
                    phi = _extract_placeholder_info(sp)
                    box = _extract_xfrm_inches(sp)
                    if phi is not None:
                        placeholder_used_count += 1
                        if phi["type"] in ("ftr", "sldNum"):
                            has_footer_or_number = True
                        if box is None:
                            lph = layout_ph_by_key.get((phi["type"], phi["idx"])) or layout_ph_by_type.get(phi["type"])
                            if lph and lph.get("box"):
                                box = dict(lph["box"])

                    # Extract text & run styling
                    tx_body = sp.find(_tag("p", "txBody"))
                    paras: list[str] = []
                    sp_fonts: list[float] = []
                    sp_families: set[str] = set()
                    if tx_body is not None:
                        for p_el in tx_body.findall(_tag("a", "p")):
                            runs_txt: list[str] = []
                            for r_el in p_el.findall(_tag("a", "r")):
                                t_el = r_el.find(_tag("a", "t"))
                                if t_el is not None and t_el.text:
                                    runs_txt.append(t_el.text)
                                r_pr = r_el.find(_tag("a", "rPr"))
                                if r_pr is not None:
                                    if r_pr.attrib.get("sz"):
                                        try:
                                            sz_pt = round(int(r_pr.attrib["sz"]) / 100.0, 1)
                                            sp_fonts.append(sz_pt)
                                            font_sizes.append(sz_pt)
                                        except ValueError:
                                            pass
                                    for ft_tag in ("latin", "ea", "cs"):
                                        ft = r_pr.find(_tag("a", ft_tag))
                                        if ft is not None and ft.attrib.get("typeface"):
                                            tf = ft.attrib["typeface"]
                                            if not tf.startswith("+"):
                                                sp_families.add(tf)
                                                font_families.add(tf)
                            line_str = "".join(runs_txt)
                            if line_str or p_el.find(_tag("a", "br")) is not None:
                                paras.append(line_str)
                    txt = "\n".join(paras).strip()

                    if phi and phi["type"] in ("title", "ctrTitle") and txt and not title_text:
                        title_text = txt
                    elif txt:
                        is_bottom_footer = (
                            box is not None
                            and box["y"] >= slide_h_in - 0.85
                            and box["h"] <= 0.6
                            and (
                                bool(re.match(r"^\d+\s*(?:/\s*\d+)?$", txt.strip()))
                                or (phi is not None and phi["type"] in ("ftr", "sldNum", "dt"))
                                or len(txt.strip()) <= 80
                            )
                        )
                        if (phi and phi["type"] in ("ftr", "sldNum", "dt")) or is_bottom_footer:
                            has_footer_or_number = True
                        else:
                            body_texts.append(txt)

                    eff_pt = min(sp_fonts) if sp_fonts else (
                        (phi.get("default_font_pt") if phi else None) or 14.0
                    )
                    ov = _estimate_text_overflow(txt, box, eff_pt)
                    if ov["overflow_risk"]:
                        overflow_shapes += 1

                    oob = False
                    if box is not None:
                        if (
                            box["x"] < -0.05
                            or box["y"] < -0.05
                            or box["x"] + box["w"] > slide_w_in + 0.08
                            or box["y"] + box["h"] > slide_h_in + 0.08
                        ):
                            oob = True
                            out_of_bounds_shapes += 1

                    shapes_info.append({
                        "is_placeholder": phi is not None,
                        "placeholder_type": phi["type"] if phi else None,
                        "placeholder_idx": phi["idx"] if phi else None,
                        "box": box,
                        "text": txt,
                        "font_pt_min": min(sp_fonts) if sp_fonts else None,
                        "font_pt_max": max(sp_fonts) if sp_fonts else None,
                        "font_families": sorted(sp_families),
                        "overflow": ov,
                        "out_of_bounds": oob,
                    })

                # Pictures
                for pic in sp_tree.findall(_tag("p", "pic")):
                    box = _extract_xfrm_inches(pic)
                    blip = pic.find(f".//{_tag('a', 'blip')}")
                    rid = blip.attrib.get(_tag("r", "embed"), "") if blip is not None else ""
                    media_part = srels.get(rid, {}).get("resolved", "")
                    img_dims = None
                    extracted_path = None
                    if media_part and media_part in names:
                        raw_img = zf.read(media_part)
                        if extract_media_dir is not None:
                            media_index += 1
                            ext = Path(media_part).suffix or ".bin"
                            out_m = extract_media_dir / f"slide{s_idx:02d}_fig{media_index:02d}{ext}"
                            out_m.write_bytes(raw_img)
                            extracted_path = str(out_m)
                            img_dims = get_image_dimensions(out_m)
                        else:
                            # Probe PNG/JPEG header in-memory via temp bytes check
                            img_dims = _probe_image_bytes(raw_img, Path(media_part).suffix.lower())
                    distortion_pct = None
                    if img_dims and box and box["w"] > 0 and box["h"] > 0 and img_dims[1] > 0:
                        nat_ratio = img_dims[0] / img_dims[1]
                        box_ratio = box["w"] / box["h"]
                        distortion_pct = round(abs(box_ratio - nat_ratio) / nat_ratio * 100.0, 2)
                    oob = False
                    if box is not None:
                        if (
                            box["x"] < -0.05
                            or box["y"] < -0.05
                            or box["x"] + box["w"] > slide_w_in + 0.08
                            or box["y"] + box["h"] > slide_h_in + 0.08
                        ):
                            oob = True
                            out_of_bounds_shapes += 1
                    images_info.append({
                        "media_part": media_part,
                        "extracted_path": extracted_path,
                        "natural_px": list(img_dims) if img_dims else None,
                        "box": box,
                        "distortion_pct": distortion_pct,
                        "out_of_bounds": oob,
                    })

                # Tables inside graphicFrame
                for gf in sp_tree.findall(_tag("p", "graphicFrame")):
                    tbl = gf.find(f".//{_tag('a', 'tbl')}")
                    if tbl is not None:
                        rows: list[list[str]] = []
                        for tr in tbl.findall(_tag("a", "tr")):
                            row_cells: list[str] = []
                            for tc in tr.findall(_tag("a", "tc")):
                                cell_t = "".join(t.text or "" for t in tc.findall(f".//{_tag('a', 't')}")).strip()
                                row_cells.append(cell_t)
                            rows.append(row_cells)
                        tables_info.append({"rows": rows, "box": _extract_xfrm_inches(gf)})

            # Speaker notes
            notes_text = ""
            if notes_part and notes_part in names:
                nroot = ET.fromstring(zf.read(notes_part))
                note_paras: list[str] = []
                for sp in nroot.findall(f".//{_tag('p', 'sp')}"):
                    phi = _extract_placeholder_info(sp)
                    if phi and phi["type"] == "sldNum":
                        continue
                    tx = sp.find(_tag("p", "txBody"))
                    if tx is not None:
                        for p_el in tx.findall(_tag("a", "p")):
                            t_str = "".join(t.text or "" for t in p_el.findall(f".//{_tag('a', 't')}")).strip()
                            if t_str:
                                note_paras.append(t_str)
                notes_text = "\n".join(note_paras).strip()

            # Check overlap between non-footer content shapes
            content_boxes = [
                sh["box"] for sh in shapes_info
                if sh["box"] and sh["text"] and sh.get("placeholder_type") not in ("ftr", "sldNum", "dt")
            ] + [im["box"] for im in images_info if im["box"]]
            overlap_pairs = _count_overlapping_boxes(content_boxes)

            slides.append({
                "slide_number": s_idx,
                "part": spart,
                "layout_part": layout_part,
                "layout_name": layout_info.get("name"),
                "layout_role": layout_info.get("role"),
                "master_part": layout_info.get("master"),
                "title": title_text,
                "body_texts": body_texts,
                "shapes": shapes_info,
                "images": images_info,
                "tables": tables_info,
                "speaker_notes": notes_text,
                "placeholder_used_count": placeholder_used_count,
                "overflow_shapes": overflow_shapes,
                "out_of_bounds_shapes": out_of_bounds_shapes,
                "overlap_pairs": overlap_pairs,
                "has_footer_or_number": has_footer_or_number,
                "font_families": sorted(font_families),
                "min_font_pt": min(font_sizes) if font_sizes else None,
                "max_font_pt": max(font_sizes) if font_sizes else None,
            })

        return {
            "valid": True,
            "path": str(pptx_path),
            "slide_size": {
                "width_emu": w_emu,
                "height_emu": h_emu,
                "width_in": round(w_emu / EMU_PER_INCH, 3),
                "height_in": round(h_emu / EMU_PER_INCH, 3),
                "aspect_ratio": _guess_aspect_label(w_emu, h_emu),
            },
            "themes": themes,
            "masters": list(masters.values()),
            "layouts": ordered_layouts,
            "slide_count": len(slides),
            "slides": slides,
            "broken_relationships": broken_rels,
        }


def _probe_image_bytes(data: bytes, ext: str) -> tuple[int, int] | None:
    import struct
    if ext == ".png" or data[:8] == b"\x89PNG\r\n\x1a\n":
        if len(data) >= 24 and data[12:16] == b"IHDR":
            w, h = struct.unpack(">II", data[16:24])
            return (int(w), int(h)) if w > 0 and h > 0 else None
    if ext in (".jpg", ".jpeg") or data[:2] == b"\xff\xd8":
        i, n = 2, len(data)
        while i + 4 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                i += 2
                continue
            if i + 4 > n:
                break
            seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
            if seg_len < 2 or i + 2 + seg_len > n:
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3):
                if i + 9 <= n:
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return (int(w), int(h)) if w > 0 and h > 0 else None
            i += 2 + seg_len
    return None


def _count_overlapping_boxes(boxes: list[dict[str, float]], tol: float = 0.08) -> int:
    count = 0
    for i in range(len(boxes)):
        a = boxes[i]
        for j in range(i + 1, len(boxes)):
            b = boxes[j]
            ix = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            iy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            if ix > tol and iy > tol:
                count += 1
    return count


def fit_aspect_box(
    img_w: int, img_h: int, box_x: float, box_y: float, box_w: float, box_h: float
) -> tuple[float, float, float, float]:
    """Scale (img_w, img_h) proportionally inside (box_x, box_y, box_w, box_h) centered."""
    if img_w <= 0 or img_h <= 0 or box_w <= 0 or box_h <= 0:
        return box_x, box_y, box_w, box_h
    scale = min(box_w / img_w, box_h / img_h)
    disp_w = img_w * scale
    disp_h = img_h * scale
    disp_x = box_x + (box_w - disp_w) / 2.0
    disp_y = box_y + (box_h - disp_h) / 2.0
    return round(disp_x, 4), round(disp_y, 4), round(disp_w, 4), round(disp_h, 4)


def _select_layout_for_slide(
    slide_spec: dict[str, Any], layouts: list[dict[str, Any]]
) -> dict[str, Any]:
    if not layouts:
        raise ValueError("Template has zero slide layouts.")

    # 1. Explicit layout_index
    if isinstance(slide_spec.get("layout_index"), int):
        idx = slide_spec["layout_index"]
        if 0 <= idx < len(layouts):
            return layouts[idx]

    # 2. Explicit layout_name
    if isinstance(slide_spec.get("layout_name"), str) and slide_spec["layout_name"].strip():
        target = slide_spec["layout_name"].strip().lower()
        for linfo in layouts:
            if linfo["name"].strip().lower() == target:
                return linfo
        for linfo in layouts:
            if target in linfo["name"].strip().lower():
                return linfo

    # 3. Semantic role match
    role = str(slide_spec.get("layout_role") or "").strip().lower()
    has_figs = bool(slide_spec.get("figures"))
    has_cols = bool(slide_spec.get("right_bullets") or slide_spec.get("columns"))
    if not role:
        stype = str(slide_spec.get("slide_type") or "").lower()
        if stype in ("cover", "title"):
            role = "cover"
        elif stype in ("section", "divider"):
            role = "section"
        elif stype in ("closing", "thank_you"):
            role = "closing"
        elif has_cols:
            role = "two_column"
        elif has_figs:
            role = "picture_with_caption"
        else:
            role = "title_and_content"

    for linfo in layouts:
        if linfo["role"] == role:
            return linfo

    if role == "picture_with_caption":
        for linfo in layouts:
            if linfo["role"] in ("two_column", "title_and_content"):
                return linfo

    for linfo in layouts:
        if linfo["role"] == "title_and_content":
            return linfo
    return layouts[0]


def _resolve_font_pair(
    template_info: dict[str, Any],
    font_policy: dict[str, Any],
    installed_fonts: list[str],
) -> dict[str, Any]:
    """Select CJK + Latin font pair anchored to template theme and installed system fonts."""
    themes = template_info.get("themes") or []
    t_fonts = themes[0].get("fonts", {}) if themes else {}
    major = t_fonts.get("major", {})
    minor = t_fonts.get("minor", {})

    title_latin = font_policy.get("title_latin") or major.get("latin") or "Calibri"
    title_ea = font_policy.get("title_ea") or major.get("ea") or "Microsoft YaHei"
    body_latin = font_policy.get("body_latin") or minor.get("latin") or "Calibri"
    body_ea = font_policy.get("body_ea") or minor.get("ea") or "Microsoft YaHei"

    remaps: list[dict[str, str]] = []
    if installed_fonts:
        installed_low = {f.lower(): f for f in installed_fonts}
        latin_fallbacks = ["DejaVu Sans", "Liberation Sans", "Noto Sans", "Arial"]
        ea_fallbacks = ["Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Zen Hei", "SimHei"]

        def pick_installed(req: str, fallbacks: list[str]) -> str:
            if req.lower() in installed_low:
                return installed_low[req.lower()]
            for fb in fallbacks:
                if fb.lower() in installed_low:
                    remaps.append({"requested": req, "mapped_to": installed_low[fb.lower()]})
                    return installed_low[fb.lower()]
            return req

        title_latin = pick_installed(title_latin, latin_fallbacks)
        body_latin = pick_installed(body_latin, latin_fallbacks)
        title_ea = pick_installed(title_ea, ea_fallbacks)
        body_ea = pick_installed(body_ea, ea_fallbacks)

    return {
        "title_latin": title_latin,
        "title_ea": title_ea,
        "body_latin": body_latin,
        "body_ea": body_ea,
        "remaps": remaps,
    }


def _compute_adaptive_font_pt(
    text: str, box: dict[str, float] | None, preferred_pt: float, floor_pt: float
) -> tuple[float, dict[str, Any]]:
    pt = preferred_pt
    ov = _estimate_text_overflow(text, box, pt)
    while ov["overflow_risk"] and pt - 1.0 >= floor_pt:
        pt -= 1.0
        ov = _estimate_text_overflow(text, box, pt)
    return round(pt, 1), ov


# ---------------------------------------------------------------------------
# Pure-stdlib synthetic fallback academic template generator
# ---------------------------------------------------------------------------

def create_fallback_academic_template(out_path: Path, aspect_ratio: str = "16:9") -> Path:
    """Create a clean, editable 5-layout OOXML template using pure stdlib."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if aspect_ratio == "4:3":
        cx, cy = int(10.0 * EMU_PER_INCH), int(7.5 * EMU_PER_INCH)
        w_in, h_in = 10.0, 7.5
    else:
        cx, cy = int(13.3333 * EMU_PER_INCH), int(7.5 * EMU_PER_INCH)
        w_in, h_in = 13.3333, 7.5

    def emu(val_in: float) -> int:
        return int(round(val_in * EMU_PER_INCH))

    def ph_xml(
        sp_id: int,
        name: str,
        ph_type: str,
        idx: str | None,
        x: float,
        y: float,
        w: float,
        h: float,
        font_pt: float = 18.0,
        bold: bool = False,
        color_hex: str = "1F2937",
        align: str = "l",
    ) -> str:
        idx_attr = f' idx="{idx}"' if idx is not None else ""
        b_attr = ' b="1"' if bold else ""
        sz_val = int(round(font_pt * 100))
        return (
            f'<p:sp>'
            f'<p:nvSpPr><p:cNvPr id="{sp_id}" name="{name}"/>'
            f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            f'<p:nvPr><p:ph type="{ph_type}"{idx_attr}/></p:nvPr></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{emu(x)}" y="{emu(y)}"/><a:ext cx="{emu(w)}" cy="{emu(h)}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            f'<p:txBody><a:bodyPr/><a:lstStyle>'
            f'<a:lvl1pPr algn="{align}"><a:defRPr sz="{sz_val}"{b_attr}>'
            f'<a:solidFill><a:srgbClr val="{color_hex}"/></a:solidFill>'
            f'<a:latin typeface="Calibri"/><a:ea typeface="Microsoft YaHei"/>'
            f'</a:defRPr></a:lvl1pPr></a:lstStyle>'
            f'<a:p><a:endParaRPr lang="en-US"/></a:p></p:txBody></p:sp>'
        )

    theme_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="AcademicTheme">'
        '<a:themeElements>'
        '<a:clrScheme name="AcademicNavy">'
        '<a:dk1><a:srgbClr val="1B365D"/></a:dk1>'
        '<a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
        '<a:dk2><a:srgbClr val="334155"/></a:dk2>'
        '<a:lt2><a:srgbClr val="F1F5F9"/></a:lt2>'
        '<a:accent1><a:srgbClr val="1D4ED8"/></a:accent1>'
        '<a:accent2><a:srgbClr val="0F766E"/></a:accent2>'
        '<a:accent3><a:srgbClr val="B45309"/></a:accent3>'
        '<a:accent4><a:srgbClr val="7C3AED"/></a:accent4>'
        '<a:accent5><a:srgbClr val="BE123C"/></a:accent5>'
        '<a:accent6><a:srgbClr val="475569"/></a:accent6>'
        '<a:hlink><a:srgbClr val="1D4ED8"/></a:hlink>'
        '<a:folHlink><a:srgbClr val="6D28D9"/></a:folHlink>'
        '</a:clrScheme>'
        '<a:fontScheme name="AcademicCJK">'
        '<a:majorFont><a:latin typeface="Calibri"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface="Calibri"/></a:majorFont>'
        '<a:minorFont><a:latin typeface="Calibri"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface="Calibri"/></a:minorFont>'
        '</a:fontScheme>'
        '<a:fmtScheme name="AcademicFmt"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
        '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
        '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
        '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>'
        '</a:fmtScheme>'
        '</a:themeElements></a:theme>'
    )

    layout_defs = [
        (
            "Title Slide",
            "title",
            [
                ph_xml(2, "Title 1", "ctrTitle", "0", 0.8, 1.8, w_in - 1.6, 1.6, 34.0, True, "1B365D", "ctr"),
                ph_xml(3, "Subtitle 2", "subTitle", "1", 1.1, 3.6, w_in - 2.2, 1.5, 18.0, False, "334155", "ctr"),
            ],
        ),
        (
            "Title and Content",
            "obj",
            [
                ph_xml(2, "Title 1", "title", "0", 0.65, 0.38, w_in - 1.3, 0.85, 24.0, True, "1B365D", "l"),
                ph_xml(3, "Content Placeholder 2", "body", "1", 0.65, 1.38, w_in - 1.3, h_in - 2.05, 16.0, False, "1F2937", "l"),
                ph_xml(4, "Footer Placeholder 3", "ftr", "10", 0.65, h_in - 0.52, w_in - 2.2, 0.32, 10.0, False, "64748B", "l"),
                ph_xml(5, "Slide Number Placeholder 4", "sldNum", "11", w_in - 1.4, h_in - 0.52, 0.75, 0.32, 10.0, False, "64748B", "r"),
            ],
        ),
        (
            "Two Content",
            "twoObj",
            [
                ph_xml(2, "Title 1", "title", "0", 0.65, 0.38, w_in - 1.3, 0.85, 24.0, True, "1B365D", "l"),
                ph_xml(3, "Left Content", "body", "1", 0.65, 1.38, (w_in - 1.6) / 2.0, h_in - 2.05, 15.0, False, "1F2937", "l"),
                ph_xml(4, "Right Content", "body", "2", 0.65 + (w_in - 1.6) / 2.0 + 0.3, 1.38, (w_in - 1.6) / 2.0, h_in - 2.05, 15.0, False, "1F2937", "l"),
                ph_xml(5, "Footer Placeholder 3", "ftr", "10", 0.65, h_in - 0.52, w_in - 2.2, 0.32, 10.0, False, "64748B", "l"),
                ph_xml(6, "Slide Number Placeholder 4", "sldNum", "11", w_in - 1.4, h_in - 0.52, 0.75, 0.32, 10.0, False, "64748B", "r"),
            ],
        ),
        (
            "Picture with Caption",
            "picTx",
            [
                ph_xml(2, "Title 1", "title", "0", 0.65, 0.38, w_in - 1.3, 0.85, 24.0, True, "1B365D", "l"),
                ph_xml(3, "Text Placeholder", "body", "1", 0.65, 1.38, (w_in - 1.6) * 0.44, h_in - 2.05, 15.0, False, "1F2937", "l"),
                ph_xml(4, "Picture Placeholder", "pic", "2", 0.65 + (w_in - 1.6) * 0.44 + 0.3, 1.38, (w_in - 1.6) * 0.56, h_in - 2.05, 12.0, False, "475569", "ctr"),
                ph_xml(5, "Footer Placeholder 3", "ftr", "10", 0.65, h_in - 0.52, w_in - 2.2, 0.32, 10.0, False, "64748B", "l"),
                ph_xml(6, "Slide Number Placeholder 4", "sldNum", "11", w_in - 1.4, h_in - 0.52, 0.75, 0.32, 10.0, False, "64748B", "r"),
            ],
        ),
        (
            "Section Header",
            "secHead",
            [
                ph_xml(2, "Title 1", "title", "0", 0.9, 2.2, w_in - 1.8, 1.2, 30.0, True, "1B365D", "l"),
                ph_xml(3, "Text Placeholder 2", "body", "1", 0.9, 3.55, w_in - 1.8, 1.4, 16.0, False, "334155", "l"),
            ],
        ),
    ]

    master_layout_rels = "".join(
        f'<Relationship Id="rId{i + 1}" Type="{REL_LAYOUT}" Target="../slideLayouts/slideLayout{i + 1}.xml"/>'
        for i in range(len(layout_defs))
    ) + f'<Relationship Id="rId{len(layout_defs) + 1}" Type="{REL_THEME}" Target="../theme/theme1.xml"/>'

    master_layout_ids = "".join(
        f'<p:sldLayoutId id="{2147483649 + i}" r:id="rId{i + 1}"/>'
        for i in range(len(layout_defs))
    )

    master_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
        '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '</p:spTree></p:cSld>'
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
        'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        f'<p:sldLayoutIdLst>{master_layout_ids}</p:sldLayoutIdLst>'
        '<p:txStyles>'
        '<p:titleStyle><a:lvl1pPr><a:defRPr sz="2400" b="1"><a:solidFill><a:srgbClr val="1B365D"/></a:solidFill></a:defRPr></a:lvl1pPr></p:titleStyle>'
        '<p:bodyStyle><a:lvl1pPr><a:defRPr sz="1600"><a:solidFill><a:srgbClr val="1F2937"/></a:solidFill></a:defRPr></a:lvl1pPr></p:bodyStyle>'
        '<p:otherStyle><a:lvl1pPr><a:defRPr sz="1200"/></a:lvl1pPr></p:otherStyle>'
        '</p:txStyles></p:sldMaster>'
    )

    pres_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f'<p:sldSz cx="{cx}" cy="{cy}"/>'
        f'<p:notesSz cx="{cy}" cy="{cx}"/>'
        '</p:presentation>'
    )

    pres_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" '
        'Target="slideMasters/slideMaster1.xml"/>'
        '</Relationships>'
    )

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="ppt/presentation.xml"/>'
        '</Relationships>'
    )

    layout_ct = "".join(
        f'<Override PartName="/ppt/slideLayouts/slideLayout{i + 1}.xml" ContentType="{CT_LAYOUT}"/>'
        for i in range(len(layout_defs))
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        '<Default Extension="jpg" ContentType="image/jpeg"/>'
        '<Default Extension="jpeg" ContentType="image/jpeg"/>'
        f'<Override PartName="/ppt/presentation.xml" ContentType="{CT_PRES}"/>'
        f'<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="{CT_MASTER}"/>'
        f'{layout_ct}'
        f'<Override PartName="/ppt/theme/theme1.xml" ContentType="{CT_THEME}"/>'
        '</Types>'
    )

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zf.writestr("ppt/presentation.xml", pres_xml.encode("utf-8"))
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels.encode("utf-8"))
        zf.writestr("ppt/slideMasters/slideMaster1.xml", master_xml.encode("utf-8"))
        zf.writestr(
            "ppt/slideMasters/_rels/slideMaster1.xml.rels",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{master_layout_rels}</Relationships>'
            ).encode("utf-8"),
        )
        zf.writestr("ppt/theme/theme1.xml", theme_xml.encode("utf-8"))
        for i, (lname, ltype, phs) in enumerate(layout_defs, start=1):
            lxml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                f'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="{ltype}" preserve="1">'
                f'<p:cSld name="{lname}"><p:spTree>'
                '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
                f'{"".join(phs)}</p:spTree></p:cSld>'
                '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>'
            )
            lrels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{REL_MASTER}" Target="../slideMasters/slideMaster1.xml"/>'
                '</Relationships>'
            )
            zf.writestr(f"ppt/slideLayouts/slideLayout{i}.xml", lxml.encode("utf-8"))
            zf.writestr(f"ppt/slideLayouts/_rels/slideLayout{i}.xml.rels", lrels.encode("utf-8"))

    return out_path


# ---------------------------------------------------------------------------
# Pure-stdlib OOXML slide writer (fallback when python-pptx is unavailable)
# ---------------------------------------------------------------------------

def _xml_escape(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _make_ooxml_run(text: str, pt: float, bold: bool, latin_font: str, ea_font: str, color_hex: str | None) -> str:
    sz = int(round(pt * 100))
    b_attr = ' b="1"' if bold else ""
    clr = f'<a:solidFill><a:srgbClr val="{color_hex.lstrip("#")}"/></a:solidFill>' if color_hex else ""
    return (
        f'<a:r><a:rPr lang="en-US" sz="{sz}"{b_attr} dirty="0">'
        f'{clr}<a:latin typeface="{_xml_escape(latin_font)}"/><a:ea typeface="{_xml_escape(ea_font)}"/>'
        f'</a:rPr><a:t>{_xml_escape(text)}</a:t></a:r>'
    )


def _make_ooxml_sp(
    sp_id: int,
    name: str,
    ph_type: str | None,
    ph_idx: str | None,
    box: dict[str, float],
    paragraphs: list[str],
    pt: float,
    bold: bool,
    latin_font: str,
    ea_font: str,
    color_hex: str | None,
    align: str = "l",
    bullet: bool = False,
) -> str:
    x = int(round(box["x"] * EMU_PER_INCH))
    y = int(round(box["y"] * EMU_PER_INCH))
    w = int(round(box["w"] * EMU_PER_INCH))
    h = int(round(box["h"] * EMU_PER_INCH))
    ph_tag = ""
    if ph_type:
        idx_a = f' idx="{ph_idx}"' if ph_idx is not None else ""
        ph_tag = f'<p:ph type="{ph_type}"{idx_a}/>'
    p_xml_list: list[str] = []
    for para in (paragraphs or [""]):
        pfx = "• " if bullet and para.strip() and not para.lstrip().startswith(("•", "-", "*")) else ""
        run_xml = _make_ooxml_run(pfx + para, pt, bold, latin_font, ea_font, color_hex)
        p_xml_list.append(f'<a:p><a:pPr algn="{align}"/>{run_xml}</a:p>')
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{sp_id}" name="{_xml_escape(name)}"/>'
        f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f'<p:nvPr>{ph_tag}</p:nvPr></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        f'<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>{"".join(p_xml_list)}</p:txBody></p:sp>'
    )


def _make_ooxml_pic(
    sp_id: int,
    name: str,
    rid: str,
    x_in: float,
    y_in: float,
    w_in: float,
    h_in: float,
) -> str:
    x = int(round(x_in * EMU_PER_INCH))
    y = int(round(y_in * EMU_PER_INCH))
    w = int(round(w_in * EMU_PER_INCH))
    h = int(round(h_in * EMU_PER_INCH))
    return (
        f'<p:pic><p:nvPicPr><p:cNvPr id="{sp_id}" name="{_xml_escape(name)}"/>'
        f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
    )


def _make_ooxml_table(
    sp_id: int,
    name: str,
    box: dict[str, float],
    rows: list[list[str]],
    pt: float,
    latin_font: str,
    ea_font: str,
) -> str:
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    if ncols <= 0:
        return ""
    x = int(round(box["x"] * EMU_PER_INCH))
    y = int(round(box["y"] * EMU_PER_INCH))
    w = int(round(box["w"] * EMU_PER_INCH))
    h = int(round(box["h"] * EMU_PER_INCH))
    col_w = max(1, w // ncols)
    row_h = max(1, h // len(rows))
    grid_cols = "".join(f'<a:gridCol w="{col_w}"/>' for _ in range(ncols))
    tr_list: list[str] = []
    for r_idx, row in enumerate(rows):
        cells: list[str] = []
        is_hdr = r_idx == 0
        fill_hex = "1B365D" if is_hdr else ("F8FAFC" if r_idx % 2 == 1 else "FFFFFF")
        txt_hex = "FFFFFF" if is_hdr else "1F2937"
        for c_idx in range(ncols):
            val = row[c_idx] if c_idx < len(row) else ""
            run_xml = _make_ooxml_run(val, pt, is_hdr, latin_font, ea_font, txt_hex)
            cells.append(
                f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p>{run_xml}</a:p></a:txBody>'
                f'<a:tcPr><a:solidFill><a:srgbClr val="{fill_hex}"/></a:solidFill></a:tcPr></a:tc>'
            )
        tr_list.append(f'<a:tr h="{row_h}">{"".join(cells)}</a:tr>')
    return (
        f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{sp_id}" name="{_xml_escape(name)}"/>'
        f'<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
        f'<p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></p:xfrm>'
        f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
        f'<a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>{grid_cols}</a:tblGrid>{"".join(tr_list)}</a:tbl>'
        f'</a:graphicData></a:graphic></p:graphicFrame>'
    )


def _make_ooxml_notes(slide_num: int, notes_text: str) -> str:
    paras = "".join(
        f'<a:p><a:r><a:rPr lang="en-US" sz="1200"/><a:t>{_xml_escape(line)}</a:t></a:r></a:p>'
        for line in (notes_text.splitlines() or [""])
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" cy="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/>'
        f'<p:txBody><a:bodyPr/><a:lstStyle/>{paras}</p:txBody></p:sp>'
        f'</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>'
    )


# ---------------------------------------------------------------------------
# Unified builder (python-pptx primary, pure-stdlib OOXML fallback)
# ---------------------------------------------------------------------------

def _prepare_slide_specs(
    deck_plan: dict[str, Any],
    template_info: dict[str, Any],
    fonts: dict[str, Any],
    allow_auto_split: bool = False,
) -> list[dict[str, Any]]:
    """Expand/normalize planned slides, optionally splitting overflowing bullet slides."""
    raw_slides = deck_plan.get("slides") or []
    slide_w = template_info["slide_size"]["width_in"]
    slide_h = template_info["slide_size"]["height_in"]
    layouts = template_info["layouts"]
    prepared: list[dict[str, Any]] = []

    for s in raw_slides:
        layout = _select_layout_for_slide(s, layouts)
        bullets = [str(b).strip() for b in (s.get("bullets") or []) if str(b).strip()]
        # Split overflowing bullet slides only when explicitly allowed and no figures/tables
        if (
            allow_auto_split
            and len(bullets) > 6
            and not s.get("figures")
            and not s.get("tables")
            and not s.get("right_bullets")
            and layout["role"] == "title_and_content"
        ):
            chunk_size = 5
            chunks = [bullets[i:i + chunk_size] for i in range(0, len(bullets), chunk_size)]
            for idx_c, ch in enumerate(chunks, start=1):
                clone = dict(s)
                clone["title"] = f"{s.get('title', '')} ({idx_c}/{len(chunks)})"
                clone["bullets"] = ch
                clone["_selected_layout"] = layout
                clone["_slide_w"] = slide_w
                clone["_slide_h"] = slide_h
                prepared.append(clone)
        else:
            clone = dict(s)
            clone["_selected_layout"] = layout
            clone["_slide_w"] = slide_w
            clone["_slide_h"] = slide_h
            prepared.append(clone)

    return prepared


def _resolve_slide_boxes(
    slide_spec: dict[str, Any],
    layout: dict[str, Any],
    slide_w: float,
    slide_h: float,
) -> dict[str, Any]:
    """Map slide content zones onto template placeholders or safe non-overlapping regions."""
    phs = layout.get("placeholders") or []
    title_ph = next((p for p in phs if p["type"] in ("ctrTitle", "title")), None)
    sub_ph = next((p for p in phs if p["type"] == "subTitle"), None)
    body_phs = [p for p in phs if p["type"] in ("body", "obj")]
    pic_ph = next((p for p in phs if p["type"] == "pic"), None)
    ftr_ph = next((p for p in phs if p["type"] == "ftr"), None)
    num_ph = next((p for p in phs if p["type"] == "sldNum"), None)

    is_cover = layout["role"] == "cover"
    default_title = (
        {"x": 0.8, "y": 1.8, "w": slide_w - 1.6, "h": 1.5}
        if is_cover
        else {"x": 0.65, "y": 0.38, "w": slide_w - 1.3, "h": 0.85}
    )
    default_body = {"x": 0.65, "y": 1.38, "w": slide_w - 1.3, "h": slide_h - 2.05}

    title_box = (title_ph or {}).get("box") or default_title
    sub_box = (sub_ph or {}).get("box") or (
        {"x": 1.0, "y": 3.55, "w": slide_w - 2.0, "h": 1.5}
        if is_cover
        else {"x": 0.65, "y": 1.25, "w": slide_w - 1.3, "h": 0.45}
    )

    has_figs = bool(slide_spec.get("figures"))
    has_tables = bool(slide_spec.get("tables"))
    has_right = bool(slide_spec.get("right_bullets"))
    has_bullets = bool(slide_spec.get("bullets"))

    body_box = (body_phs[0].get("box") if body_phs else None) or dict(default_body)
    right_box = (body_phs[1].get("box") if len(body_phs) >= 2 else None)
    fig_box = (pic_ph.get("box") if pic_ph else None)

    # Split content area cleanly if needed without overlap
    if has_right and right_box is None:
        half_w = (body_box["w"] - 0.3) / 2.0
        right_box = {"x": round(body_box["x"] + half_w + 0.3, 3), "y": body_box["y"], "w": round(half_w, 3), "h": body_box["h"]}
        body_box = {"x": body_box["x"], "y": body_box["y"], "w": round(half_w, 3), "h": body_box["h"]}

    if (has_figs or has_tables) and fig_box is None:
        if has_bullets:
            left_w = round((body_box["w"] - 0.3) * 0.44, 3)
            right_w = round(body_box["w"] - left_w - 0.3, 3)
            fig_box = {"x": round(body_box["x"] + left_w + 0.3, 3), "y": body_box["y"], "w": right_w, "h": body_box["h"]}
            body_box = {"x": body_box["x"], "y": body_box["y"], "w": left_w, "h": body_box["h"]}
        else:
            fig_box = dict(body_box)

    ftr_box = (ftr_ph or {}).get("box") or {"x": 0.65, "y": round(slide_h - 0.50, 3), "w": round(slide_w - 2.2, 3), "h": 0.32}
    num_box = (num_ph or {}).get("box") or {"x": round(slide_w - 1.4, 3), "y": round(slide_h - 0.50, 3), "w": 0.75, "h": 0.32}

    return {
        "title_ph": title_ph,
        "sub_ph": sub_ph,
        "body_phs": body_phs,
        "pic_ph": pic_ph,
        "ftr_ph": ftr_ph,
        "num_ph": num_ph,
        "title_box": title_box,
        "sub_box": sub_box,
        "body_box": body_box,
        "right_box": right_box,
        "fig_box": fig_box,
        "ftr_box": ftr_box,
        "num_box": num_box,
    }


def _resolve_figure_asset(
    fig_spec: dict[str, Any], work_dir: Path
) -> tuple[Path | None, tuple[int, int] | None, str | None]:
    """Resolve image path; rasterize PDF/SVG if needed and tools exist."""
    raw_path = fig_spec.get("path") or ""
    if not raw_path:
        return None, None, "missing_figure_path"
    p = Path(raw_path)
    if not p.exists():
        return None, None, f"missing_figure_file:{raw_path}"

    ext = p.suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".gif", ".bmp"):
        dims = get_image_dimensions(p)
        if not dims:
            return None, None, f"unreadable_image_dimensions:{raw_path}"
        return p, dims, None

    if ext == ".pdf":
        conv_dir = work_dir / "converted_figures"
        conv_dir.mkdir(parents=True, exist_ok=True)
        out_png = conv_dir / f"{p.stem}.png"
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(p))
            page_idx = int(fig_spec.get("page", 1)) - 1
            if 0 <= page_idx < len(doc):
                pix = doc[page_idx].get_pixmap(dpi=200)
                pix.save(str(out_png))
                dims = get_image_dimensions(out_png)
                return out_png, dims, None
        except Exception:
            pass
        if shutil.which("pdftoppm"):
            import subprocess
            prefix = conv_dir / p.stem
            proc = subprocess.run(
                ["pdftoppm", "-png", "-r", "200", "-singlefile", str(p), str(prefix)],
                capture_output=True,
                timeout=30,
            )
            if proc.returncode == 0 and out_png.exists():
                return out_png, get_image_dimensions(out_png), None
        return None, None, f"pdf_figure_conversion_unavailable:{raw_path}"

    if ext == ".svg":
        conv_dir = work_dir / "converted_figures"
        conv_dir.mkdir(parents=True, exist_ok=True)
        out_png = conv_dir / f"{p.stem}.png"
        try:
            import cairosvg  # type: ignore

            cairosvg.svg2png(url=str(p), write_to=str(out_png), scale=2.0)
            if out_png.exists():
                return out_png, get_image_dimensions(out_png), None
        except Exception:
            pass
        if shutil.which("rsvg-convert"):
            import subprocess
            proc = subprocess.run(
                ["rsvg-convert", "-f", "png", "-z", "2", str(p), "-o", str(out_png)],
                capture_output=True,
                timeout=30,
            )
            if proc.returncode == 0 and out_png.exists():
                return out_png, get_image_dimensions(out_png), None
        return None, None, f"svg_figure_rasterizer_unavailable:{raw_path}"

    return None, None, f"unsupported_figure_extension:{ext}"


def build_deck_from_plan(
    deck_plan: dict[str, Any],
    template_path: Path,
    out_pptx_path: Path,
    work_dir: Path,
    installed_fonts: list[str] | None = None,
    force_stdlib: bool = False,
) -> dict[str, Any]:
    """Build or adapt an editable PPTX strictly inheriting target template."""
    template_info = inspect_pptx(template_path)
    if not template_info.get("valid"):
        raise ValueError(f"Invalid template PPTX: {template_info.get('error')}")

    font_policy = deck_plan.get("font_policy") or {}
    fonts = _resolve_font_pair(template_info, font_policy, installed_fonts or [])
    allow_split = bool(deck_plan.get("allow_auto_split", False))
    slides = _prepare_slide_specs(deck_plan, template_info, fonts, allow_auto_split=allow_split)
    total_slides = len(slides)
    footer_label = str(deck_plan.get("footer") or deck_plan.get("short_title") or "").strip()

    themes = template_info.get("themes") or []
    t_colors = themes[0].get("colors", {}) if themes else {}
    dk1 = t_colors.get("dk1") or "#1B365D"
    dk2 = t_colors.get("dk2") or "#334155"
    lt1 = t_colors.get("lt1") or "#FFFFFF"
    cr = contrast_ratio(dk1, lt1)
    if cr is not None and cr < 4.5:
        dk1 = "#111827"

    use_python_pptx = False
    if not force_stdlib:
        try:
            import pptx  # type: ignore  # noqa: F401
            use_python_pptx = True
        except Exception:
            use_python_pptx = False

    build_notes: list[dict[str, Any]] = []
    if use_python_pptx:
        engine = "python-pptx"
        _build_with_python_pptx(
            slides, template_path, template_info, out_pptx_path, work_dir,
            fonts, dk1, dk2, footer_label, total_slides, build_notes,
        )
    else:
        engine = "stdlib-ooxml"
        _build_with_stdlib_ooxml(
            slides, template_path, template_info, out_pptx_path, work_dir,
            fonts, dk1, dk2, footer_label, total_slides, build_notes,
        )

    post_audit = inspect_pptx(out_pptx_path)
    return {
        "engine": engine,
        "output_pptx": str(out_pptx_path),
        "template_path": str(template_path),
        "fonts": fonts,
        "slide_count": total_slides,
        "build_notes": build_notes,
        "post_audit": post_audit,
    }


def _apply_run_font_pptx(run: Any, pt: float, bold: bool, latin: str, ea: str, hex_color: str) -> None:
    from pptx.dml.color import RGBColor  # type: ignore
    from pptx.oxml.ns import qn  # type: ignore
    from pptx.util import Pt  # type: ignore

    run.font.size = Pt(pt)
    run.font.bold = bold
    run.font.name = latin
    rgb = hex_color.lstrip("#")
    if len(rgb) == 6:
        run.font.color.rgb = RGBColor.from_string(rgb)
    rpr = run._r.get_or_add_rPr()
    ea_el = rpr.find(qn("a:ea"))
    if ea_el is None:
        from pptx.oxml import parse_xml  # type: ignore
        ea_el = parse_xml(f'<a:ea xmlns:a="{NS["a"]}" typeface="{_xml_escape(ea)}"/>')
        rpr.append(ea_el)
    else:
        ea_el.set("typeface", ea)


def _find_pptx_placeholder(slide: Any, ph_meta: dict[str, Any] | None) -> Any | None:
    if not ph_meta:
        return None
    target_idx = str(ph_meta["idx"])
    for ph in slide.placeholders:
        if str(ph.placeholder_format.idx) == target_idx:
            return ph
    return None


def _remove_pptx_shape(shape: Any) -> None:
    sp = shape._element
    sp.getparent().remove(sp)


def _build_with_python_pptx(
    slides: list[dict[str, Any]],
    template_path: Path,
    template_info: dict[str, Any],
    out_pptx_path: Path,
    work_dir: Path,
    fonts: dict[str, Any],
    dk1: str,
    dk2: str,
    footer_label: str,
    total_slides: int,
    build_notes: list[dict[str, Any]],
) -> None:
    from pptx import Presentation  # type: ignore
    from pptx.util import Inches  # type: ignore

    prs = Presentation(str(template_path))
    # Cleanly remove existing sample slides from template
    for sld_id in list(prs.slides._sldIdLst):
        rId = sld_id.rId
        prs.part.drop_rel(rId)
        prs.slides._sldIdLst.remove(sld_id)

    for s_idx, s_spec in enumerate(slides, start=1):
        layout_meta = s_spec["_selected_layout"]
        slide_w = s_spec["_slide_w"]
        slide_h = s_spec["_slide_h"]
        # Match layout object in prs.slide_layouts
        layout_obj = None
        if 0 <= layout_meta["index"] < len(prs.slide_layouts):
            cand = prs.slide_layouts[layout_meta["index"]]
            if cand.name == layout_meta["name"]:
                layout_obj = cand
        if layout_obj is None:
            for cand in prs.slide_layouts:
                if cand.name == layout_meta["name"]:
                    layout_obj = cand
                    break
        if layout_obj is None:
            layout_obj = prs.slide_layouts[min(layout_meta["index"], len(prs.slide_layouts) - 1)]

        slide = prs.slides.add_slide(layout_obj)
        boxes = _resolve_slide_boxes(s_spec, layout_meta, slide_w, slide_h)
        s_warnings: list[str] = []

        # Title
        title_txt = str(s_spec.get("title") or "").strip()
        is_cover = layout_meta["role"] == "cover"
        pref_title_pt = 32.0 if is_cover else 22.0
        title_pt, title_ov = _compute_adaptive_font_pt(title_txt, boxes["title_box"], pref_title_pt, 17.0)
        if title_ov["overflow_risk"]:
            s_warnings.append("title_overflow_risk")
        t_ph = _find_pptx_placeholder(slide, boxes["title_ph"])
        if t_ph is not None:
            tf = t_ph.text_frame
            tf.clear()
            tf.word_wrap = True
            p = tf.paragraphs[0]
            r = p.add_run()
            r.text = title_txt
            _apply_run_font_pptx(r, title_pt, True, fonts["title_latin"], fonts["title_ea"], dk1)
        elif title_txt:
            tb = slide.shapes.add_textbox(
                Inches(boxes["title_box"]["x"]), Inches(boxes["title_box"]["y"]),
                Inches(boxes["title_box"]["w"]), Inches(boxes["title_box"]["h"]),
            )
            tf = tb.text_frame
            tf.word_wrap = True
            r = tf.paragraphs[0].add_run()
            r.text = title_txt
            _apply_run_font_pptx(r, title_pt, True, fonts["title_latin"], fonts["title_ea"], dk1)
            s_warnings.append("title_placeholder_fallback")

        # Subtitle / claim banner (on cover or section, or subtitle placeholder)
        sub_txt = str(s_spec.get("subtitle") or s_spec.get("claim") or "").strip()
        s_ph = _find_pptx_placeholder(slide, boxes["sub_ph"])
        if s_ph is not None and sub_txt:
            tf = s_ph.text_frame
            tf.clear()
            tf.word_wrap = True
            sub_pt, _ = _compute_adaptive_font_pt(sub_txt, boxes["sub_box"], 17.0 if is_cover else 13.5, 11.0)
            r = tf.paragraphs[0].add_run()
            r.text = sub_txt
            _apply_run_font_pptx(r, sub_pt, False, fonts["body_latin"], fonts["body_ea"], dk2)
        elif s_ph is not None and not sub_txt:
            _remove_pptx_shape(s_ph)

        # Body bullets
        bullets = [str(b).strip() for b in (s_spec.get("bullets") or []) if str(b).strip()]
        if not is_cover and sub_txt and s_ph is None and not bullets:
            bullets = [sub_txt]
        elif not is_cover and sub_txt and s_ph is None and bullets:
            bullets = [f"核心主张：{sub_txt}"] + bullets

        b_ph = _find_pptx_placeholder(slide, boxes["body_phs"][0] if boxes["body_phs"] else None)
        if bullets:
            joined = "\n".join(bullets)
            body_pt, body_ov = _compute_adaptive_font_pt(joined, boxes["body_box"], 15.0, 11.0)
            if body_ov["overflow_risk"]:
                s_warnings.append("body_overflow_risk")
            if b_ph is not None:
                # Adjust placeholder width if sharing with figure/right column
                b_ph.left = Inches(boxes["body_box"]["x"])
                b_ph.top = Inches(boxes["body_box"]["y"])
                b_ph.width = Inches(boxes["body_box"]["w"])
                b_ph.height = Inches(boxes["body_box"]["h"])
                tf = b_ph.text_frame
            else:
                tb = slide.shapes.add_textbox(
                    Inches(boxes["body_box"]["x"]), Inches(boxes["body_box"]["y"]),
                    Inches(boxes["body_box"]["w"]), Inches(boxes["body_box"]["h"]),
                )
                tf = tb.text_frame
                s_warnings.append("body_placeholder_fallback")
            tf.clear()
            tf.word_wrap = True
            for i_b, line in enumerate(bullets):
                p = tf.paragraphs[0] if i_b == 0 else tf.add_paragraph()
                r = p.add_run()
                r.text = line if line.startswith(("•", "-", "*")) else f"• {line}"
                _apply_run_font_pptx(r, body_pt, False, fonts["body_latin"], fonts["body_ea"], dk1)
        elif b_ph is not None:
            _remove_pptx_shape(b_ph)

        # Right column bullets (two-column layout)
        r_bullets = [str(b).strip() for b in (s_spec.get("right_bullets") or []) if str(b).strip()]
        r_ph = _find_pptx_placeholder(slide, boxes["body_phs"][1] if len(boxes["body_phs"]) >= 2 else None)
        if r_bullets and boxes["right_box"]:
            joined_r = "\n".join(r_bullets)
            r_pt, r_ov = _compute_adaptive_font_pt(joined_r, boxes["right_box"], 15.0, 11.0)
            if r_ov["overflow_risk"]:
                s_warnings.append("right_body_overflow_risk")
            if r_ph is not None:
                tf = r_ph.text_frame
            else:
                tb = slide.shapes.add_textbox(
                    Inches(boxes["right_box"]["x"]), Inches(boxes["right_box"]["y"]),
                    Inches(boxes["right_box"]["w"]), Inches(boxes["right_box"]["h"]),
                )
                tf = tb.text_frame
                s_warnings.append("right_placeholder_fallback")
            tf.clear()
            tf.word_wrap = True
            for i_b, line in enumerate(r_bullets):
                p = tf.paragraphs[0] if i_b == 0 else tf.add_paragraph()
                r = p.add_run()
                r.text = line if line.startswith(("•", "-", "*")) else f"• {line}"
                _apply_run_font_pptx(r, r_pt, False, fonts["body_latin"], fonts["body_ea"], dk1)
        elif r_ph is not None:
            _remove_pptx_shape(r_ph)

        # Figures (aspect-ratio preserving!)
        p_ph = _find_pptx_placeholder(slide, boxes["pic_ph"])
        if p_ph is not None:
            _remove_pptx_shape(p_ph)
        figs = s_spec.get("figures") or []
        if figs and boxes["fig_box"]:
            fbox = boxes["fig_box"]
            n_figs = len(figs)
            cols = 2 if n_figs > 1 and fbox["w"] >= 5.5 else 1
            rows_cnt = math.ceil(n_figs / cols)
            cell_w = (fbox["w"] - 0.15 * (cols - 1)) / cols
            cell_h = (fbox["h"] - 0.35 * rows_cnt) / rows_cnt
            for idx_f, fig in enumerate(figs):
                rc = idx_f // cols
                cc = idx_f % cols
                cx = fbox["x"] + cc * (cell_w + 0.15)
                cy = fbox["y"] + rc * (cell_h + 0.35)
                asset_path, dims, err = _resolve_figure_asset(fig, work_dir)
                if err or not asset_path:
                    s_warnings.append(err or "figure_missing")
                    continue
                if dims:
                    dx, dy, dw, dh = fit_aspect_box(dims[0], dims[1], cx, cy, cell_w, cell_h)
                else:
                    dx, dy, dw, dh = cx, cy, cell_w, cell_h
                slide.shapes.add_picture(str(asset_path), Inches(dx), Inches(dy), Inches(dw), Inches(dh))
                cap = str(fig.get("caption") or "").strip()
                if cap:
                    cb = slide.shapes.add_textbox(Inches(cx), Inches(dy + dh + 0.03), Inches(cell_w), Inches(0.28))
                    ctf = cb.text_frame
                    ctf.word_wrap = True
                    cr_run = ctf.paragraphs[0].add_run()
                    cr_run.text = cap
                    _apply_run_font_pptx(cr_run, 10.5, False, fonts["body_latin"], fonts["body_ea"], dk2)

        # Tables
        tables = s_spec.get("tables") or []
        if tables and boxes["fig_box"]:
            tbox = boxes["fig_box"]
            rows_data = tables[0].get("rows") or []
            if rows_data and rows_data[0]:
                nrows, ncols = len(rows_data), max(len(r) for r in rows_data)
                tbl_shape = slide.shapes.add_table(
                    nrows, ncols, Inches(tbox["x"]), Inches(tbox["y"]), Inches(tbox["w"]), Inches(min(tbox["h"], 0.45 * nrows + 0.3))
                )
                tbl = tbl_shape.table
                for r_i, row in enumerate(rows_data):
                    for c_i in range(ncols):
                        cell = tbl.cell(r_i, c_i)
                        cell.text = str(row[c_i]) if c_i < len(row) else ""
                        for p in cell.text_frame.paragraphs:
                            for run in p.runs:
                                _apply_run_font_pptx(run, 11.5, r_i == 0, fonts["body_latin"], fonts["body_ea"], dk1)

        # Footer & Slide Number (consistent across non-cover slides, or if placeholders exist)
        f_ph = _find_pptx_placeholder(slide, boxes["ftr_ph"])
        n_ph = _find_pptx_placeholder(slide, boxes["num_ph"])
        if f_ph is not None:
            tf = f_ph.text_frame
            tf.clear()
            r = tf.paragraphs[0].add_run()
            r.text = footer_label
            _apply_run_font_pptx(r, 10.0, False, fonts["body_latin"], fonts["body_ea"], dk2)
        elif footer_label and not is_cover:
            fb = slide.shapes.add_textbox(
                Inches(boxes["ftr_box"]["x"]), Inches(boxes["ftr_box"]["y"]),
                Inches(boxes["ftr_box"]["w"]), Inches(boxes["ftr_box"]["h"]),
            )
            r = fb.text_frame.paragraphs[0].add_run()
            r.text = footer_label
            _apply_run_font_pptx(r, 10.0, False, fonts["body_latin"], fonts["body_ea"], dk2)

        num_text = f"{s_idx} / {total_slides}"
        if n_ph is not None:
            tf = n_ph.text_frame
            tf.clear()
            r = tf.paragraphs[0].add_run()
            r.text = num_text
            _apply_run_font_pptx(r, 10.0, False, fonts["body_latin"], fonts["body_ea"], dk2)
        elif not is_cover:
            nb = slide.shapes.add_textbox(
                Inches(boxes["num_box"]["x"]), Inches(boxes["num_box"]["y"]),
                Inches(boxes["num_box"]["w"]), Inches(boxes["num_box"]["h"]),
            )
            r = nb.text_frame.paragraphs[0].add_run()
            r.text = num_text
            _apply_run_font_pptx(r, 10.0, False, fonts["body_latin"], fonts["body_ea"], dk2)

        # Speaker notes + evidence anchors
        notes_parts: list[str] = []
        if s_spec.get("speaker_notes"):
            notes_parts.append(str(s_spec["speaker_notes"]).strip())
        anchors = s_spec.get("evidence_anchors") or []
        if anchors:
            notes_parts.append("Evidence: " + "; ".join(str(a) for a in anchors))
        if notes_parts:
            notes_slide = slide.notes_slide
            notes_slide.notes_text_frame.text = "\n".join(notes_parts)
        else:
            s_warnings.append("missing_speaker_notes")

        build_notes.append({"slide_number": s_idx, "layout_used": layout_meta["name"], "warnings": s_warnings})

    out_pptx_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx_path))


def _build_with_stdlib_ooxml(
    slides: list[dict[str, Any]],
    template_path: Path,
    template_info: dict[str, Any],
    out_pptx_path: Path,
    work_dir: Path,
    fonts: dict[str, Any],
    dk1: str,
    dk2: str,
    footer_label: str,
    total_slides: int,
    build_notes: list[dict[str, Any]],
) -> None:
    """Pure-stdlib OOXML slide generation preserving template masters/layouts/themes."""
    out_pptx_path.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(template_path, "r") as zf_in:
        in_names = zf_in.namelist()
        pres_root = ET.fromstring(zf_in.read("ppt/presentation.xml"))
        pres_rels_root = ET.fromstring(zf_in.read("ppt/_rels/presentation.xml.rels"))
        ct_root = ET.fromstring(zf_in.read("[Content_Types].xml"))

        # Strip old slide overrides & old slide relationships
        old_slide_parts = {
            n for n in in_names
            if re.match(r"^ppt/(?:slides|notesSlides)/", n)
        }
        for rel in list(pres_rels_root):
            if rel.attrib.get("Type") == REL_SLIDE:
                pres_rels_root.remove(rel)
        sld_id_lst = pres_root.find(_tag("p", "sldIdLst"))
        if sld_id_lst is None:
            sld_id_lst = ET.SubElement(pres_root, _tag("p", "sldIdLst"))
        else:
            for child in list(sld_id_lst):
                sld_id_lst.remove(child)

        for ov in list(ct_root.findall(_tag("ct", "Override"))):
            pname = ov.attrib.get("PartName", "").lstrip("/")
            if pname in old_slide_parts:
                ct_root.remove(ov)

        # Ensure png/jpeg defaults exist in Content_Types
        existing_exts = {
            d.attrib.get("Extension", "").lower()
            for d in ct_root.findall(_tag("ct", "Default"))
        }
        for ext_name, mime in (("png", "image/png"), ("jpg", "image/jpeg"), ("jpeg", "image/jpeg"), ("gif", "image/gif")):
            if ext_name not in existing_exts:
                d_el = ET.SubElement(ct_root, _tag("ct", "Default"))
                d_el.set("Extension", ext_name)
                d_el.set("ContentType", mime)

        existing_rids = {rel.attrib.get("Id", "") for rel in pres_rels_root}
        next_rid_num = 1
        while f"rId{next_rid_num}" in existing_rids:
            next_rid_num += 1

        # Existing media counter
        media_idx = 1
        while any(f"ppt/media/adapted_img_{media_idx}" in n for n in in_names):
            media_idx += 1

        new_parts: dict[str, bytes] = {}

        for s_idx, s_spec in enumerate(slides, start=1):
            layout_meta = s_spec["_selected_layout"]
            slide_w = s_spec["_slide_w"]
            slide_h = s_spec["_slide_h"]
            boxes = _resolve_slide_boxes(s_spec, layout_meta, slide_w, slide_h)
            is_cover = layout_meta["role"] == "cover"
            s_warnings: list[str] = []

            sp_id = 2
            shapes_xml: list[str] = []
            slide_rels: list[str] = []
            layout_rel_target = posixpath.relpath(layout_meta["part"], "ppt/slides").replace("\\", "/")
            slide_rels.append(f'<Relationship Id="rId1" Type="{REL_LAYOUT}" Target="{layout_rel_target}"/>')
            s_rid_num = 2

            # Title
            title_txt = str(s_spec.get("title") or "").strip()
            title_pt, title_ov = _compute_adaptive_font_pt(title_txt, boxes["title_box"], 32.0 if is_cover else 22.0, 17.0)
            if title_ov["overflow_risk"]:
                s_warnings.append("title_overflow_risk")
            t_ph = boxes["title_ph"]
            shapes_xml.append(
                _make_ooxml_sp(
                    sp_id, "Title", t_ph["type"] if t_ph else None, t_ph["idx"] if t_ph else None,
                    boxes["title_box"], [title_txt], title_pt, True, fonts["title_latin"], fonts["title_ea"], dk1,
                    align="ctr" if is_cover else "l",
                )
            )
            sp_id += 1

            # Subtitle
            sub_txt = str(s_spec.get("subtitle") or s_spec.get("claim") or "").strip()
            s_ph = boxes["sub_ph"]
            if s_ph and sub_txt:
                sub_pt, _ = _compute_adaptive_font_pt(sub_txt, boxes["sub_box"], 17.0 if is_cover else 13.5, 11.0)
                shapes_xml.append(
                    _make_ooxml_sp(
                        sp_id, "Subtitle", s_ph["type"], s_ph["idx"],
                        boxes["sub_box"], [sub_txt], sub_pt, False, fonts["body_latin"], fonts["body_ea"], dk2,
                        align="ctr" if is_cover else "l",
                    )
                )
                sp_id += 1

            # Body
            bullets = [str(b).strip() for b in (s_spec.get("bullets") or []) if str(b).strip()]
            if not is_cover and sub_txt and not s_ph:
                bullets = ([f"核心主张：{sub_txt}"] + bullets) if bullets else [sub_txt]
            b_ph = boxes["body_phs"][0] if boxes["body_phs"] else None
            if bullets:
                body_pt, body_ov = _compute_adaptive_font_pt("\n".join(bullets), boxes["body_box"], 15.0, 11.0)
                if body_ov["overflow_risk"]:
                    s_warnings.append("body_overflow_risk")
                shapes_xml.append(
                    _make_ooxml_sp(
                        sp_id, "Body", b_ph["type"] if b_ph else None, b_ph["idx"] if b_ph else None,
                        boxes["body_box"], bullets, body_pt, False, fonts["body_latin"], fonts["body_ea"], dk1,
                        bullet=True,
                    )
                )
                sp_id += 1

            # Right column
            r_bullets = [str(b).strip() for b in (s_spec.get("right_bullets") or []) if str(b).strip()]
            r_ph = boxes["body_phs"][1] if len(boxes["body_phs"]) >= 2 else None
            if r_bullets and boxes["right_box"]:
                r_pt, r_ov = _compute_adaptive_font_pt("\n".join(r_bullets), boxes["right_box"], 15.0, 11.0)
                if r_ov["overflow_risk"]:
                    s_warnings.append("right_body_overflow_risk")
                shapes_xml.append(
                    _make_ooxml_sp(
                        sp_id, "RightBody", r_ph["type"] if r_ph else None, r_ph["idx"] if r_ph else None,
                        boxes["right_box"], r_bullets, r_pt, False, fonts["body_latin"], fonts["body_ea"], dk1,
                        bullet=True,
                    )
                )
                sp_id += 1

            # Figures
            figs = s_spec.get("figures") or []
            if figs and boxes["fig_box"]:
                fbox = boxes["fig_box"]
                n_figs = len(figs)
                cols = 2 if n_figs > 1 and fbox["w"] >= 5.5 else 1
                rows_cnt = math.ceil(n_figs / cols)
                cell_w = (fbox["w"] - 0.15 * (cols - 1)) / cols
                cell_h = (fbox["h"] - 0.35 * rows_cnt) / rows_cnt
                for idx_f, fig in enumerate(figs):
                    rc = idx_f // cols
                    cc = idx_f % cols
                    cx = fbox["x"] + cc * (cell_w + 0.15)
                    cy = fbox["y"] + rc * (cell_h + 0.35)
                    asset_path, dims, err = _resolve_figure_asset(fig, work_dir)
                    if err or not asset_path:
                        s_warnings.append(err or "figure_missing")
                        continue
                    if dims:
                        dx, dy, dw, dh = fit_aspect_box(dims[0], dims[1], cx, cy, cell_w, cell_h)
                    else:
                        dx, dy, dw, dh = cx, cy, cell_w, cell_h
                    media_name = f"adapted_img_{media_idx}{asset_path.suffix.lower()}"
                    media_idx += 1
                    new_parts[f"ppt/media/{media_name}"] = asset_path.read_bytes()
                    rid = f"rId{s_rid_num}"
                    s_rid_num += 1
                    slide_rels.append(f'<Relationship Id="{rid}" Type="{REL_IMAGE}" Target="../media/{media_name}"/>')
                    shapes_xml.append(_make_ooxml_pic(sp_id, f"Picture {sp_id}", rid, dx, dy, dw, dh))
                    sp_id += 1
                    cap = str(fig.get("caption") or "").strip()
                    if cap:
                        shapes_xml.append(
                            _make_ooxml_sp(
                                sp_id, f"Caption {sp_id}", None, None,
                                {"x": cx, "y": dy + dh + 0.03, "w": cell_w, "h": 0.28},
                                [cap], 10.5, False, fonts["body_latin"], fonts["body_ea"], dk2,
                            )
                        )
                        sp_id += 1

            # Tables
            tables = s_spec.get("tables") or []
            if tables and boxes["fig_box"]:
                rows_data = [[str(c) for c in row] for row in (tables[0].get("rows") or [])]
                if rows_data and rows_data[0]:
                    tbox = dict(boxes["fig_box"])
                    tbox["h"] = min(tbox["h"], 0.45 * len(rows_data) + 0.3)
                    shapes_xml.append(
                        _make_ooxml_table(sp_id, f"Table {sp_id}", tbox, rows_data, 11.5, fonts["body_latin"], fonts["body_ea"])
                    )
                    sp_id += 1

            # Footer & Slide number
            f_ph = boxes["ftr_ph"]
            n_ph = boxes["num_ph"]
            if f_ph is not None or (footer_label and not is_cover):
                shapes_xml.append(
                    _make_ooxml_sp(
                        sp_id, "Footer", f_ph["type"] if f_ph else None, f_ph["idx"] if f_ph else None,
                        boxes["ftr_box"], [footer_label], 10.0, False, fonts["body_latin"], fonts["body_ea"], dk2,
                    )
                )
                sp_id += 1
            if n_ph is not None or not is_cover:
                shapes_xml.append(
                    _make_ooxml_sp(
                        sp_id, "SlideNumber", n_ph["type"] if n_ph else None, n_ph["idx"] if n_ph else None,
                        boxes["num_box"], [f"{s_idx} / {total_slides}"], 10.0, False, fonts["body_latin"], fonts["body_ea"], dk2,
                        align="r",
                    )
                )
                sp_id += 1

            # Notes
            notes_parts: list[str] = []
            if s_spec.get("speaker_notes"):
                notes_parts.append(str(s_spec["speaker_notes"]).strip())
            anchors = s_spec.get("evidence_anchors") or []
            if anchors:
                notes_parts.append("Evidence: " + "; ".join(str(a) for a in anchors))
            if notes_parts:
                n_rid = f"rId{s_rid_num}"
                s_rid_num += 1
                slide_rels.append(f'<Relationship Id="{n_rid}" Type="{REL_NOTES}" Target="../notesSlides/notesSlide{s_idx}.xml"/>')
                new_parts[f"ppt/notesSlides/notesSlide{s_idx}.xml"] = _make_ooxml_notes(s_idx, "\n".join(notes_parts)).encode("utf-8")
                new_parts[f"ppt/notesSlides/_rels/notesSlide{s_idx}.xml.rels"] = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    f'<Relationship Id="rId1" Type="{REL_SLIDE}" Target="../slides/slide{s_idx}.xml"/>'
                    '</Relationships>'
                ).encode("utf-8")
                ov_n = ET.SubElement(ct_root, _tag("ct", "Override"))
                ov_n.set("PartName", f"/ppt/notesSlides/notesSlide{s_idx}.xml")
                ov_n.set("ContentType", CT_NOTES)
            else:
                s_warnings.append("missing_speaker_notes")

            slide_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                '<p:cSld><p:spTree>'
                '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
                f'{"".join(shapes_xml)}</p:spTree></p:cSld>'
                '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
            )
            new_parts[f"ppt/slides/slide{s_idx}.xml"] = slide_xml.encode("utf-8")
            new_parts[f"ppt/slides/_rels/slide{s_idx}.xml.rels"] = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(slide_rels)}</Relationships>'
            ).encode("utf-8")

            ov_s = ET.SubElement(ct_root, _tag("ct", "Override"))
            ov_s.set("PartName", f"/ppt/slides/slide{s_idx}.xml")
            ov_s.set("ContentType", CT_SLIDE)

            pres_rid = f"rId{next_rid_num}"
            next_rid_num += 1
            rel_el = ET.SubElement(pres_rels_root, _tag("rel", "Relationship"))
            rel_el.set("Id", pres_rid)
            rel_el.set("Type", REL_SLIDE)
            rel_el.set("Target", f"slides/slide{s_idx}.xml")

            sid_el = ET.SubElement(sld_id_lst, _tag("p", "sldId"))
            sid_el.set("id", str(255 + s_idx))
            sid_el.set(_tag("r", "id"), pres_rid)

            build_notes.append({"slide_number": s_idx, "layout_used": layout_meta["name"], "warnings": s_warnings})

        with zipfile.ZipFile(out_pptx_path, "w", compression=zipfile.ZIP_DEFLATED) as zf_out:
            for item in zf_in.infolist():
                n = item.filename
                if n in old_slide_parts or n in (
                    "ppt/presentation.xml",
                    "ppt/_rels/presentation.xml.rels",
                    "[Content_Types].xml",
                ):
                    continue
                if n in new_parts:
                    continue
                zf_out.writestr(n, zf_in.read(n))
            zf_out.writestr("ppt/presentation.xml", ET.tostring(pres_root, encoding="utf-8", xml_declaration=True))
            zf_out.writestr("ppt/_rels/presentation.xml.rels", ET.tostring(pres_rels_root, encoding="utf-8", xml_declaration=True))
            zf_out.writestr("[Content_Types].xml", ET.tostring(ct_root, encoding="utf-8", xml_declaration=True))
            for k, v in new_parts.items():
                zf_out.writestr(k, v)
