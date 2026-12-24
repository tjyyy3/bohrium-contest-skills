#!/usr/bin/env python3
"""Dual-engine OOXML PPTX inspector, template adapter, and pure-stdlib builder."""
import sys

sys.dont_write_bytecode = True

import posixpath
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from common import find_png_jpeg_size, normalize_space

EMU_PER_PT = 12700.0
SLIDE_W_PT_DEFAULT = 960.0   # 13.333 in (16:9)
SLIDE_H_PT_DEFAULT = 540.0   # 7.5 in (16:9)

NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
}

GENERIC_SAFE_FONTS = {
    "arial", "calibri", "cambria", "consolas", "courier new", "dejavu sans",
    "dejavu serif", "georgia", "helvetica", "liberation sans", "liberation serif",
    "noto sans", "noto sans cjk sc", "noto serif", "segoe ui", "simhei", "simsun",
    "times new roman", "verdana", "sans-serif", "serif", "monospace",
}


def _pt_to_emu(pt: float) -> int:
    return int(round(pt * EMU_PER_PT))


def _emu_to_pt(emu_str: Optional[str]) -> Optional[float]:
    if emu_str is None:
        return None
    try:
        return round(int(emu_str) / EMU_PER_PT, 2)
    except (TypeError, ValueError):
        return None


def _resolve_zip_target(base_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    base_dir = posixpath.dirname(base_part)
    return posixpath.normpath(posixpath.join(base_dir, target))


def _read_rels(zf: zipfile.ZipFile, part_path: str) -> Dict[str, Dict[str, str]]:
    dirname = posixpath.dirname(part_path)
    basename = posixpath.basename(part_path)
    rels_path = posixpath.join(dirname, "_rels", f"{basename}.rels") if dirname else f"_rels/{basename}.rels"
    rels: Dict[str, Dict[str, str]] = {}
    if rels_path not in zf.namelist():
        return rels
    root = ET.fromstring(zf.read(rels_path))
    for el in root.findall("rel:Relationship", NS):
        rid = el.attrib.get("Id", "")
        tgt = el.attrib.get("Target", "")
        rtype = el.attrib.get("Type", "")
        rels[rid] = {
            "id": rid,
            "type": rtype,
            "target": tgt,
            "resolved": _resolve_zip_target(part_path, tgt),
        }
    return rels


def _extract_xfrm_pt(sp_el: ET.Element) -> Optional[Dict[str, float]]:
    sp_pr = sp_el.find("p:spPr", NS)
    if sp_pr is None:
        return None
    xfrm = sp_pr.find("a:xfrm", NS)
    if xfrm is None:
        return None
    off = xfrm.find("a:off", NS)
    ext = xfrm.find("a:ext", NS)
    if off is None or ext is None:
        return None
    x = _emu_to_pt(off.attrib.get("x"))
    y = _emu_to_pt(off.attrib.get("y"))
    w = _emu_to_pt(ext.attrib.get("cx"))
    h = _emu_to_pt(ext.attrib.get("cy"))
    if None in (x, y, w, h):
        return None
    return {"x_pt": x, "y_pt": y, "w_pt": w, "h_pt": h}


def _extract_sp_text(sp_el: ET.Element) -> str:
    tx_body = sp_el.find("p:txBody", NS)
    if tx_body is None:
        return ""
    paras = []
    for p in tx_body.findall("a:p", NS):
        runs = [t.text or "" for t in p.findall(".//a:t", NS)]
        line = "".join(runs).strip()
        if line:
            paras.append(line)
    return "\n".join(paras)


def _extract_sp_fonts(sp_el: ET.Element) -> List[str]:
    fonts = []
    for el in sp_el.findall(".//a:latin", NS) + sp_el.findall(".//a:ea", NS):
        tf = el.attrib.get("typeface", "").strip()
        if tf and not tf.startswith("+"):
            fonts.append(tf)
    return fonts


def inspect_pptx(pptx_path: Path, system_fonts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Inspect any .pptx template or starting deck using pure-stdlib OOXML parsing."""
    if not pptx_path.exists():
        return {"path": str(pptx_path), "valid": False, "error": "file_not_found"}
    try:
        zf = zipfile.ZipFile(pptx_path, "r")
    except zipfile.BadZipFile:
        return {"path": str(pptx_path), "valid": False, "error": "invalid_zip_or_encrypted_pptx"}
    except Exception as exc:
        return {"path": str(pptx_path), "valid": False, "error": str(exc)}

    with zf:
        names = set(zf.namelist())
        if "ppt/presentation.xml" not in names:
            return {"path": str(pptx_path), "valid": False, "error": "missing_presentation_xml"}

        pres_root = ET.fromstring(zf.read("ppt/presentation.xml"))
        sld_sz = pres_root.find("p:sldSz", NS)
        slide_w_pt = _emu_to_pt(sld_sz.attrib.get("cx")) if sld_sz is not None else SLIDE_W_PT_DEFAULT
        slide_h_pt = _emu_to_pt(sld_sz.attrib.get("cy")) if sld_sz is not None else SLIDE_H_PT_DEFAULT
        slide_w_pt = slide_w_pt or SLIDE_W_PT_DEFAULT
        slide_h_pt = slide_h_pt or SLIDE_H_PT_DEFAULT

        pres_rels = _read_rels(zf, "ppt/presentation.xml")

        # Theme inspection
        theme_fonts: Dict[str, str] = {}
        theme_colors: Dict[str, str] = {}
        theme_parts = sorted(n for n in names if n.startswith("ppt/theme/theme") and n.endswith(".xml"))
        if theme_parts:
            t_root = ET.fromstring(zf.read(theme_parts[0]))
            maj = t_root.find(".//a:majorFont/a:latin", NS)
            mnr = t_root.find(".//a:minorFont/a:latin", NS)
            if maj is not None and maj.attrib.get("typeface"):
                theme_fonts["major"] = maj.attrib["typeface"]
            if mnr is not None and mnr.attrib.get("typeface"):
                theme_fonts["minor"] = mnr.attrib["typeface"]
            clr_scheme = t_root.find(".//a:clrScheme", NS)
            if clr_scheme is not None:
                for child in clr_scheme:
                    tag = child.tag.split("}")[-1]
                    srgb = child.find("a:srgbClr", NS)
                    sys_clr = child.find("a:sysClr", NS)
                    if srgb is not None and srgb.attrib.get("val"):
                        theme_colors[tag] = "#" + srgb.attrib["val"]
                    elif sys_clr is not None and sys_clr.attrib.get("lastClr"):
                        theme_colors[tag] = "#" + sys_clr.attrib["lastClr"]

        # Master placeholders for inheritance
        master_phs: Dict[str, Dict[str, Any]] = {}
        master_parts = sorted(n for n in names if n.startswith("ppt/slideMasters/slideMaster") and n.endswith(".xml"))
        for mp in master_parts:
            m_root = ET.fromstring(zf.read(mp))
            for sp in m_root.findall(".//p:spTree/p:sp", NS):
                ph = sp.find(".//p:nvPr/p:ph", NS)
                if ph is None:
                    continue
                ptype = ph.attrib.get("type", "body")
                pidx = ph.attrib.get("idx", "0")
                box = _extract_xfrm_pt(sp)
                if box:
                    master_phs[f"{ptype}:{pidx}"] = box
                    if ptype not in master_phs:
                        master_phs[ptype] = box

        # Layouts
        layout_parts = sorted(
            (n for n in names if n.startswith("ppt/slideLayouts/slideLayout") and n.endswith(".xml")),
            key=lambda p: (len(p), p),
        )
        layouts: List[Dict[str, Any]] = []
        used_fonts = set(theme_fonts.values())
        for idx, lp in enumerate(layout_parts):
            l_root = ET.fromstring(zf.read(lp))
            csld = l_root.find("p:cSld", NS)
            lname = csld.attrib.get("name", f"Layout_{idx}") if csld is not None else f"Layout_{idx}"
            phs: List[Dict[str, Any]] = []
            for sp in l_root.findall(".//p:spTree/p:sp", NS):
                ph = sp.find(".//p:nvPr/p:ph", NS)
                if ph is None:
                    continue
                ptype = ph.attrib.get("type", "body")
                pidx = ph.attrib.get("idx", "0")
                cnv = sp.find(".//p:cNvPr", NS)
                pname = cnv.attrib.get("name", ptype) if cnv is not None else ptype
                box = _extract_xfrm_pt(sp) or master_phs.get(f"{ptype}:{pidx}") or master_phs.get(ptype)
                if box is None:
                    if ptype in ("title", "ctrTitle"):
                        box = {"x_pt": 44.0, "y_pt": 28.0, "w_pt": slide_w_pt - 88.0, "h_pt": 64.0}
                    elif ptype in ("ftr", "sldNum", "dt"):
                        box = {"x_pt": 44.0, "y_pt": slide_h_pt - 34.0, "w_pt": slide_w_pt - 88.0, "h_pt": 22.0}
                    else:
                        box = {"x_pt": 44.0, "y_pt": 106.0, "w_pt": slide_w_pt - 88.0, "h_pt": slide_h_pt - 154.0}
                phs.append({"type": ptype, "idx": pidx, "name": pname, **box})
                used_fonts.update(_extract_sp_fonts(sp))
            layouts.append({
                "layout_index": idx,
                "part": lp,
                "layout_name": lname,
                "placeholders": phs,
            })

        # Existing slides
        slides_info: List[Dict[str, Any]] = []
        sld_id_lst = pres_root.find("p:sldIdLst", NS)
        slide_rids = []
        if sld_id_lst is not None:
            for sid in sld_id_lst.findall("p:sldId", NS):
                rid = sid.attrib.get(f"{{{NS['r']}}}id", "")
                if rid in pres_rels:
                    slide_rids.append(pres_rels[rid]["resolved"])
        if not slide_rids:
            slide_rids = sorted(n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml"))

        for s_idx, spath in enumerate(slide_rids, start=1):
            if spath not in names:
                continue
            s_root = ET.fromstring(zf.read(spath))
            s_rels = _read_rels(zf, spath)
            layout_part = next(
                (v["resolved"] for v in s_rels.values() if v["type"].endswith("/slideLayout")),
                None,
            )
            notes_part = next(
                (v["resolved"] for v in s_rels.values() if v["type"].endswith("/notesSlide")),
                None,
            )
            texts: List[str] = []
            title_text = ""
            shape_count = 0
            for sp in s_root.findall(".//p:spTree/p:sp", NS):
                shape_count += 1
                used_fonts.update(_extract_sp_fonts(sp))
                txt = _extract_sp_text(sp)
                ph = sp.find(".//p:nvPr/p:ph", NS)
                ptype = ph.attrib.get("type", "") if ph is not None else ""
                if ptype in ("title", "ctrTitle") and txt and not title_text:
                    title_text = txt
                elif txt:
                    texts.append(txt)
            pic_count = len(s_root.findall(".//p:spTree/p:pic", NS))
            tbl_count = len(s_root.findall(".//a:tbl", NS))
            notes_text = ""
            if notes_part and notes_part in names:
                n_root = ET.fromstring(zf.read(notes_part))
                note_chunks = [_extract_sp_text(sp) for sp in n_root.findall(".//p:spTree/p:sp", NS)]
                notes_text = "\n".join(c for c in note_chunks if c and not c.isdigit())

            slides_info.append({
                "slide_number": s_idx,
                "part": spath,
                "layout_part": layout_part,
                "title": title_text,
                "body_preview": normalize_space(" ".join(texts))[:220],
                "shape_count": shape_count,
                "pic_count": pic_count,
                "table_count": tbl_count,
                "has_notes": bool(notes_text.strip()),
            })

        # Font availability check
        missing_fonts: List[str] = []
        if system_fonts and system_fonts.get("available"):
            installed_lower = {f.lower() for f in system_fonts.get("families", [])}
            for uf in sorted(used_fonts):
                if uf.lower() not in installed_lower and uf.lower() not in GENERIC_SAFE_FONTS:
                    missing_fonts.append(uf)

        return {
            "path": str(pptx_path),
            "valid": True,
            "slide_width_pt": slide_w_pt,
            "slide_height_pt": slide_h_pt,
            "theme_fonts": theme_fonts,
            "theme_colors": theme_colors,
            "layout_count": len(layouts),
            "layouts": layouts,
            "existing_slide_count": len(slides_info),
            "existing_slides": slides_info,
            "declared_fonts": sorted(used_fonts),
            "missing_fonts": missing_fonts,
        }


def _fit_box_preserve_aspect(img_w: int, img_h: int, box: Dict[str, float]) -> Dict[str, float]:
    if img_w <= 0 or img_h <= 0:
        return dict(box)
    aspect = img_w / img_h
    bw, bh = box["w_pt"], box["h_pt"]
    if bw / max(bh, 1.0) > aspect:
        new_h = bh
        new_w = bh * aspect
    else:
        new_w = bw
        new_h = bw / aspect
    return {
        "x_pt": round(box["x_pt"] + (bw - new_w) / 2.0, 2),
        "y_pt": round(box["y_pt"] + (bh - new_h) / 2.0, 2),
        "w_pt": round(new_w, 2),
        "h_pt": round(new_h, 2),
    }


def _choose_font_family(template_info: Optional[Dict[str, Any]], system_fonts: Optional[Dict[str, Any]]) -> str:
    if template_info and template_info.get("theme_fonts", {}).get("minor"):
        tf = template_info["theme_fonts"]["minor"]
        if not system_fonts or not system_fonts.get("available"):
            return tf
        installed = {f.lower() for f in system_fonts.get("families", [])}
        if tf.lower() in installed:
            return tf
    if system_fonts and system_fonts.get("available"):
        installed = {f.lower(): f for f in system_fonts.get("families", [])}
        for candidate in ("Noto Sans CJK SC", "Noto Sans", "DejaVu Sans", "Liberation Sans", "Calibri", "Arial"):
            if candidate.lower() in installed:
                return installed[candidate.lower()]
    return "DejaVu Sans"


def _compute_slide_boxes(
    slide_spec: Dict[str, Any],
    slide_w_pt: float,
    slide_h_pt: float,
) -> Dict[str, Any]:
    """Compute non-overlapping, slide-bounded geometry for title, body, visual/table, and footer."""
    role = slide_spec.get("role", "content")
    has_visual = bool(slide_spec.get("visual") and slide_spec["visual"].get("image_path"))
    has_table = bool(slide_spec.get("table") and slide_spec["table"].get("rows"))
    has_right_panel = has_visual or has_table

    margin_x = 44.0
    footer_h = 22.0
    footer_y = slide_h_pt - 30.0
    max_content_bottom = footer_y - 10.0

    if role == "title":
        return {
            "mode": "title_slide",
            "title_box": {"x_pt": 64.0, "y_pt": round(slide_h_pt * 0.22, 1), "w_pt": slide_w_pt - 128.0, "h_pt": 130.0},
            "subtitle_box": {"x_pt": 64.0, "y_pt": round(slide_h_pt * 0.48, 1), "w_pt": slide_w_pt - 128.0, "h_pt": 120.0},
            "body_box": None,
            "visual_box": None,
            "caption_box": None,
            "footer_box": {"x_pt": margin_x, "y_pt": footer_y, "w_pt": slide_w_pt - 2 * margin_x, "h_pt": footer_h},
        }

    title_box = {"x_pt": margin_x, "y_pt": 22.0, "w_pt": slide_w_pt - 2 * margin_x, "h_pt": 62.0}
    content_y = 96.0
    content_h = max_content_bottom - content_y

    if has_right_panel:
        bullets = slide_spec.get("bullets") or []
        if bullets:
            left_w = round((slide_w_pt - 2 * margin_x - 20.0) * 0.47, 1)
            right_x = margin_x + left_w + 20.0
            right_w = slide_w_pt - margin_x - right_x
            body_box = {"x_pt": margin_x, "y_pt": content_y, "w_pt": left_w, "h_pt": content_h}
            vis_h = content_h - 32.0 if has_visual else content_h
            visual_box = {"x_pt": right_x, "y_pt": content_y, "w_pt": right_w, "h_pt": vis_h}
            caption_box = {"x_pt": right_x, "y_pt": content_y + vis_h + 4.0, "w_pt": right_w, "h_pt": 26.0} if has_visual else None
        else:
            body_box = None
            vis_h = content_h - 32.0 if has_visual else content_h
            visual_box = {"x_pt": margin_x, "y_pt": content_y, "w_pt": slide_w_pt - 2 * margin_x, "h_pt": vis_h}
            caption_box = {"x_pt": margin_x, "y_pt": content_y + vis_h + 4.0, "w_pt": slide_w_pt - 2 * margin_x, "h_pt": 26.0} if has_visual else None
    else:
        body_box = {"x_pt": margin_x, "y_pt": content_y, "w_pt": slide_w_pt - 2 * margin_x, "h_pt": content_h}
        visual_box = None
        caption_box = None

    return {
        "mode": "two_col" if (has_right_panel and body_box) else ("visual_only" if has_right_panel else "single_col"),
        "title_box": title_box,
        "subtitle_box": None,
        "body_box": body_box,
        "visual_box": visual_box,
        "caption_box": caption_box,
        "footer_box": {"x_pt": margin_x, "y_pt": footer_y, "w_pt": slide_w_pt - 2 * margin_x, "h_pt": footer_h},
    }


def _build_with_python_pptx(
    deck_plan: Dict[str, Any],
    output_path: Path,
    template_path: Optional[Path],
    template_info: Optional[Dict[str, Any]],
    font_family: str,
) -> Dict[str, Any]:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt

    meta = deck_plan.get("deck_meta", {})
    mode = meta.get("template_mode", "clean_master")
    slides_spec = deck_plan.get("slides", [])
    adjustments: List[str] = []

    if template_path and template_path.exists():
        prs = Presentation(str(template_path))
        slide_w_pt = round(prs.slide_width / EMU_PER_PT, 2)
        slide_h_pt = round(prs.slide_height / EMU_PER_PT, 2)
        # In from_template mode, drop sample template slides cleanly if any exist
        if mode == "from_template" and len(prs.slides) > 0:
            sld_id_lst = prs.slides._sldIdLst
            for sld_id in list(sld_id_lst):
                rId = sld_id.rId
                prs.part.drop_rel(rId)
                sld_id_lst.remove(sld_id)
            adjustments.append("Cleared sample template slides while preserving slide masters, layouts, and theme.")
    else:
        prs = Presentation()
        prs.slide_width = _pt_to_emu(SLIDE_W_PT_DEFAULT)
        prs.slide_height = _pt_to_emu(SLIDE_H_PT_DEFAULT)
        slide_w_pt = SLIDE_W_PT_DEFAULT
        slide_h_pt = SLIDE_H_PT_DEFAULT

    navy = RGBColor(0x1B, 0x36, 0x5D)
    slate = RGBColor(0x1E, 0x29, 0x3B)
    muted = RGBColor(0x64, 0x74, 0x8B)
    accent = RGBColor(0x0F, 0x76, 0x6E)
    tbl_header_bg = RGBColor(0x1B, 0x36, 0x5D)
    tbl_alt_bg = RGBColor(0xF1, 0xF5, 0xF9)

    recorded_slides: List[Dict[str, Any]] = []

    def _pick_layout(spec: Dict[str, Any]) -> Any:
        layouts = prs.slide_layouts
        req_idx = spec.get("layout_index")
        req_name = (spec.get("layout_name") or "").lower()
        if isinstance(req_idx, int) and 0 <= req_idx < len(layouts):
            return layouts[req_idx]
        if req_name:
            for lay in layouts:
                if req_name in (lay.name or "").lower():
                    return lay
        if spec.get("role") == "title":
            return layouts[0]
        return layouts[min(1, len(layouts) - 1)]

    def _style_textbox(tf: Any, lines: List[str], font_pt: float, color: RGBColor, bold: bool = False, bullet: bool = False) -> None:
        tf.word_wrap = True
        tf.margin_left = _pt_to_emu(6)
        tf.margin_right = _pt_to_emu(6)
        tf.margin_top = _pt_to_emu(4)
        tf.margin_bottom = _pt_to_emu(4)
        for i, line in enumerate(lines):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            prefix = "• " if bullet and not line.lstrip().startswith(("•", "-", "*")) else ""
            p.text = f"{prefix}{line}"
            p.space_after = _pt_to_emu(5)
            for run in p.runs:
                run.font.name = font_family
                run.font.size = Pt(font_pt)
                run.font.color.rgb = color
                run.font.bold = bold

    use_existing = (mode == "adapt_starting" and len(prs.slides) > 0)
    if use_existing and len(prs.slides) > len(slides_spec):
        sld_id_lst = prs.slides._sldIdLst
        for sld_id in list(sld_id_lst)[len(slides_spec):]:
            prs.part.drop_rel(sld_id.rId)
            sld_id_lst.remove(sld_id)
        adjustments.append(f"Trimmed starting deck from {len(prs.slides) + 1}+ slides to {len(slides_spec)} planned slides.")

    for idx, spec in enumerate(slides_spec):
        s_num = spec.get("slide_number", idx + 1)
        boxes = _compute_slide_boxes(spec, slide_w_pt, slide_h_pt)
        shapes_meta: List[Dict[str, Any]] = []

        if use_existing and idx < len(prs.slides):
            slide = prs.slides[idx]
            # Remove non-placeholder content shapes from adapted slide so new layout doesn't collide
            for shp in list(slide.shapes):
                if not shp.is_placeholder:
                    sp_el = shp._element
                    sp_el.getparent().remove(sp_el)
        else:
            layout = _pick_layout(spec)
            slide = prs.slides.add_slide(layout)

        # Find title & primary body placeholder if template has them (track by _element!)
        title_ph = None
        body_ph = None
        for shp in slide.placeholders:
            ptype = str(shp.placeholder_format.type)
            if "TITLE" in ptype and title_ph is None:
                title_ph = shp
            elif ("BODY" in ptype or "OBJECT" in ptype or "SUBTITLE" in ptype) and body_ph is None:
                body_ph = shp

        keep_elems = {el for el in (title_ph._element if title_ph is not None else None, body_ph._element if body_ph is not None else None) if el is not None}
        # Remove unused extra placeholders on content slides to avoid empty boxes/overlaps
        for shp in list(slide.placeholders):
            if shp._element not in keep_elems:
                ptype = str(shp.placeholder_format.type)
                if "FOOTER" in ptype or "SLIDE_NUMBER" in ptype or "DATE" in ptype:
                    continue
                sp_el = shp._element
                sp_el.getparent().remove(sp_el)

        title_text = spec.get("claim_title", "")
        title_font = float(spec.get("title_font_pt", 26.0 if spec.get("role") == "title" else 20.0))
        body_font = float(spec.get("body_font_pt", 15.0 if spec.get("role") == "title" else 13.5))

        tbox = boxes["title_box"]
        if title_ph is not None:
            if not template_path:
                title_ph.left, title_ph.top = _pt_to_emu(tbox["x_pt"]), _pt_to_emu(tbox["y_pt"])
                title_ph.width, title_ph.height = _pt_to_emu(tbox["w_pt"]), _pt_to_emu(tbox["h_pt"])
            t_actual = {
                "x_pt": round(title_ph.left / EMU_PER_PT, 2),
                "y_pt": round(title_ph.top / EMU_PER_PT, 2),
                "w_pt": round(title_ph.width / EMU_PER_PT, 2),
                "h_pt": round(title_ph.height / EMU_PER_PT, 2),
            }
            _style_textbox(title_ph.text_frame, [title_text], title_font, navy, bold=True)
        else:
            tb = slide.shapes.add_textbox(_pt_to_emu(tbox["x_pt"]), _pt_to_emu(tbox["y_pt"]), _pt_to_emu(tbox["w_pt"]), _pt_to_emu(tbox["h_pt"]))
            t_actual = dict(tbox)
            _style_textbox(tb.text_frame, [title_text], title_font, navy, bold=True)
        shapes_meta.append({"kind": "title", "text": title_text, "font_pt": title_font, **t_actual})

        # Ensure content/visual boxes never overlap template title bottom
        if spec.get("role") != "title":
            min_content_y = t_actual["y_pt"] + t_actual["h_pt"] + 8.0
            for bk in ("body_box", "visual_box"):
                if boxes.get(bk) and boxes[bk]["y_pt"] < min_content_y:
                    delta = min_content_y - boxes[bk]["y_pt"]
                    boxes[bk]["y_pt"] = round(min_content_y, 2)
                    boxes[bk]["h_pt"] = round(max(60.0, boxes[bk]["h_pt"] - delta), 2)
            if boxes.get("visual_box") and boxes.get("caption_box"):
                boxes["caption_box"]["y_pt"] = round(boxes["visual_box"]["y_pt"] + boxes["visual_box"]["h_pt"] + 4.0, 2)

        # Subtitle or bullets
        if spec.get("role") == "title":
            sub_lines = spec.get("bullets") or [spec.get("subtitle", "")]
            sub_lines = [s for s in sub_lines if s]
            sbox = boxes["subtitle_box"]
            if body_ph is not None and sub_lines:
                if not template_path:
                    body_ph.left, body_ph.top = _pt_to_emu(sbox["x_pt"]), _pt_to_emu(sbox["y_pt"])
                    body_ph.width, body_ph.height = _pt_to_emu(sbox["w_pt"]), _pt_to_emu(sbox["h_pt"])
                _style_textbox(body_ph.text_frame, sub_lines, body_font, slate)
                b_actual = {
                    "x_pt": round(body_ph.left / EMU_PER_PT, 2),
                    "y_pt": round(body_ph.top / EMU_PER_PT, 2),
                    "w_pt": round(body_ph.width / EMU_PER_PT, 2),
                    "h_pt": round(body_ph.height / EMU_PER_PT, 2),
                }
                shapes_meta.append({"kind": "subtitle", "text": "\n".join(sub_lines), "font_pt": body_font, **b_actual})
            elif sub_lines:
                tb = slide.shapes.add_textbox(_pt_to_emu(sbox["x_pt"]), _pt_to_emu(sbox["y_pt"]), _pt_to_emu(sbox["w_pt"]), _pt_to_emu(sbox["h_pt"]))
                _style_textbox(tb.text_frame, sub_lines, body_font, slate)
                shapes_meta.append({"kind": "subtitle", "text": "\n".join(sub_lines), "font_pt": body_font, **sbox})
        else:
            bullets = [str(b) for b in (spec.get("bullets") or []) if str(b).strip()]
            bbox = boxes["body_box"]
            if bbox and bullets:
                if body_ph is not None:
                    # Adapt placeholder width if splitting into 2 columns or using clean_master
                    if boxes["mode"] == "two_col" or not template_path:
                        body_ph.left = _pt_to_emu(bbox["x_pt"])
                        body_ph.top = _pt_to_emu(bbox["y_pt"])
                        body_ph.width = _pt_to_emu(bbox["w_pt"])
                        body_ph.height = _pt_to_emu(bbox["h_pt"])
                        if template_path and boxes["mode"] == "two_col":
                            adjustments.append(f"Slide {s_num}: adapted content placeholder width for side-by-side figure/table.")
                    # Respect template title bottom so body never overlaps template title
                    min_y = t_actual["y_pt"] + t_actual["h_pt"] + 8.0
                    if body_ph.top / EMU_PER_PT < min_y:
                        body_ph.top = _pt_to_emu(min_y)
                        body_ph.height = _pt_to_emu(max(60.0, slide_h_pt - 36.0 - min_y))
                    _style_textbox(body_ph.text_frame, bullets, body_font, slate, bullet=True)
                    b_actual = {
                        "x_pt": round(body_ph.left / EMU_PER_PT, 2),
                        "y_pt": round(body_ph.top / EMU_PER_PT, 2),
                        "w_pt": round(body_ph.width / EMU_PER_PT, 2),
                        "h_pt": round(body_ph.height / EMU_PER_PT, 2),
                    }
                    shapes_meta.append({"kind": "body", "text": "\n".join(bullets), "font_pt": body_font, **b_actual})
                else:
                    tb = slide.shapes.add_textbox(_pt_to_emu(bbox["x_pt"]), _pt_to_emu(bbox["y_pt"]), _pt_to_emu(bbox["w_pt"]), _pt_to_emu(bbox["h_pt"]))
                    _style_textbox(tb.text_frame, bullets, body_font, slate, bullet=True)
                    shapes_meta.append({"kind": "body", "text": "\n".join(bullets), "font_pt": body_font, **bbox})
            elif body_ph is not None:
                sp_el = body_ph._element
                sp_el.getparent().remove(sp_el)

        # Visual image
        vis = spec.get("visual") or {}
        if vis.get("image_path") and boxes["visual_box"]:
            img_path = Path(vis["image_path"])
            if img_path.exists():
                dims = find_png_jpeg_size(img_path)
                placed = _fit_box_preserve_aspect(dims[0], dims[1], boxes["visual_box"]) if dims else dict(boxes["visual_box"])
                slide.shapes.add_picture(str(img_path), _pt_to_emu(placed["x_pt"]), _pt_to_emu(placed["y_pt"]), _pt_to_emu(placed["w_pt"]), _pt_to_emu(placed["h_pt"]))
                shapes_meta.append({"kind": "image", "ref_id": vis.get("ref_id", ""), **placed})
                if boxes["caption_box"] and vis.get("caption_note"):
                    cbox = boxes["caption_box"]
                    ctb = slide.shapes.add_textbox(_pt_to_emu(cbox["x_pt"]), _pt_to_emu(cbox["y_pt"]), _pt_to_emu(cbox["w_pt"]), _pt_to_emu(cbox["h_pt"]))
                    _style_textbox(ctb.text_frame, [vis["caption_note"]], 10.5, muted)
                    shapes_meta.append({"kind": "caption", "text": vis["caption_note"], "font_pt": 10.5, **cbox})

        # Native table
        tbl_spec = spec.get("table") or {}
        if tbl_spec.get("rows") and boxes["visual_box"]:
            headers = [str(h) for h in tbl_spec.get("headers", [])]
            rows = [[str(c) for c in r] for r in tbl_spec["rows"]]
            all_rows = ([headers] if headers else []) + rows
            n_rows = len(all_rows)
            n_cols = max((len(r) for r in all_rows), default=1)
            vbox = boxes["visual_box"]
            row_h = min(30.0, max(20.0, vbox["h_pt"] / max(n_rows, 1)))
            tbl_h = min(vbox["h_pt"], row_h * n_rows)
            tbl_shape = slide.shapes.add_table(n_rows, n_cols, _pt_to_emu(vbox["x_pt"]), _pt_to_emu(vbox["y_pt"]), _pt_to_emu(vbox["w_pt"]), _pt_to_emu(tbl_h))
            tbl = tbl_shape.table
            for r_i, row_vals in enumerate(all_rows):
                for c_i in range(n_cols):
                    cell = tbl.cell(r_i, c_i)
                    cell.text = row_vals[c_i] if c_i < len(row_vals) else ""
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    if headers and r_i == 0:
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = tbl_header_bg
                    elif r_i % 2 == 1:
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = tbl_alt_bg
                    for p in cell.text_frame.paragraphs:
                        p.alignment = PP_ALIGN.LEFT
                        for run in p.runs:
                            run.font.name = font_family
                            run.font.size = Pt(11.0)
                            run.font.bold = bool(headers and r_i == 0)
                            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF) if (headers and r_i == 0) else slate
            shapes_meta.append({"kind": "table", "n_rows": n_rows, "n_cols": n_cols, "x_pt": vbox["x_pt"], "y_pt": vbox["y_pt"], "w_pt": vbox["w_pt"], "h_pt": round(tbl_h, 2)})

        # Footer (only add explicit footer if clean_master so template footers are not overwritten)
        if not template_path:
            fbox = boxes["footer_box"]
            ftb = slide.shapes.add_textbox(_pt_to_emu(fbox["x_pt"]), _pt_to_emu(fbox["y_pt"]), _pt_to_emu(fbox["w_pt"]), _pt_to_emu(fbox["h_pt"]))
            ev_refs = ", ".join(a.get("figure_or_table_id") or f"p.{a.get('page', '?')}" for a in spec.get("evidence_anchors", []) if a)
            footer_str = f"Slide {s_num}/{len(slides_spec)}  |  Source: {ev_refs or 'paper'}"
            _style_textbox(ftb.text_frame, [footer_str], 10.0, muted)
            shapes_meta.append({"kind": "footer", "text": footer_str, "font_pt": 10.0, **fbox})

        # Speaker notes
        notes = (spec.get("speaker_notes") or "").strip()
        if notes:
            slide.notes_slide.notes_text_frame.text = notes

        recorded_slides.append({"slide_number": s_num, "shapes": shapes_meta})

    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return {
        "engine": "python-pptx",
        "output_path": str(output_path),
        "slide_width_pt": slide_w_pt,
        "slide_height_pt": slide_h_pt,
        "slide_count": len(slides_spec),
        "font_family": font_family,
        "adjustments": adjustments,
        "slides_geometry": recorded_slides,
    }


def _stdlib_sp_xml(
    shape_id: int,
    name: str,
    box: Dict[str, float],
    paragraphs: List[str],
    font_pt: float,
    color_hex: str,
    font_family: str,
    bold: bool = False,
    bullet: bool = False,
    ph_type: Optional[str] = None,
    ph_idx: Optional[str] = None,
) -> str:
    x, y, w, h = _pt_to_emu(box["x_pt"]), _pt_to_emu(box["y_pt"]), _pt_to_emu(box["w_pt"]), _pt_to_emu(box["h_pt"])
    sz = int(round(font_pt * 100))
    b_attr = ' b="1"' if bold else ""
    ph_xml = ""
    if ph_type is not None:
        idx_attr = f' idx="{xml_escape(ph_idx)}"' if ph_idx is not None else ""
        ph_xml = f'<p:ph type="{xml_escape(ph_type)}"{idx_attr}/>'
    p_xml_list = []
    for line in (paragraphs or [""]):
        prefix = "• " if bullet and line and not line.lstrip().startswith(("•", "-", "*")) else ""
        txt = xml_escape(f"{prefix}{line}")
        p_xml_list.append(
            f'<a:p><a:pPr><a:spcAft><a:spcPts val="500"/></a:spcAft></a:pPr>'
            f'<a:r><a:rPr lang="en-US" sz="{sz}"{b_attr} dirty="0">'
            f'<a:solidFill><a:srgbClr val="{color_hex}"/></a:solidFill>'
            f'<a:latin typeface="{xml_escape(font_family)}"/><a:ea typeface="{xml_escape(font_family)}"/>'
            f'</a:rPr><a:t>{txt}</a:t></a:r></a:p>'
        )
    return (
        f'<p:sp>'
        f'<p:nvSpPr><p:cNvPr id="{shape_id}" name="{xml_escape(name)}"/><p:cNvSpPr txBox="1"/><p:nvPr>{ph_xml}</p:nvPr></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
        f'<p:txBody><a:bodyPr wrap="square" lIns="76200" tIns="50800" rIns="76200" bIns="50800"/><a:lstStyle/>'
        f'{"".join(p_xml_list)}</p:txBody></p:sp>'
    )


def _stdlib_table_xml(shape_id: int, box: Dict[str, float], headers: List[str], rows: List[List[str]], font_family: str) -> Tuple[str, float]:
    all_rows = ([headers] if headers else []) + rows
    n_rows = len(all_rows)
    n_cols = max((len(r) for r in all_rows), default=1)
    row_h_pt = min(30.0, max(20.0, box["h_pt"] / max(n_rows, 1)))
    total_h_pt = min(box["h_pt"], row_h_pt * n_rows)
    x, y, w, h = _pt_to_emu(box["x_pt"]), _pt_to_emu(box["y_pt"]), _pt_to_emu(box["w_pt"]), _pt_to_emu(total_h_pt)
    col_w = int(w // max(n_cols, 1))
    row_h = int(h // max(n_rows, 1))

    grid_cols = "".join(f'<a:gridCol w="{col_w}"/>' for _ in range(n_cols))
    tr_xml = []
    for r_i, r_vals in enumerate(all_rows):
        is_hdr = bool(headers and r_i == 0)
        bg_hex = "1B365D" if is_hdr else ("F1F5F9" if r_i % 2 == 1 else "FFFFFF")
        fg_hex = "FFFFFF" if is_hdr else "1E293B"
        b_attr = ' b="1"' if is_hdr else ""
        tcs = []
        for c_i in range(n_cols):
            val = xml_escape(r_vals[c_i] if c_i < len(r_vals) else "")
            tcs.append(
                f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/>'
                f'<a:p><a:r><a:rPr lang="en-US" sz="1100"{b_attr}><a:solidFill><a:srgbClr val="{fg_hex}"/></a:solidFill>'
                f'<a:latin typeface="{xml_escape(font_family)}"/><a:ea typeface="{xml_escape(font_family)}"/></a:rPr>'
                f'<a:t>{val}</a:t></a:r></a:p></a:txBody>'
                f'<a:tcPr anchor="ctr"><a:solidFill><a:srgbClr val="{bg_hex}"/></a:solidFill></a:tcPr></a:tc>'
            )
        tr_xml.append(f'<a:tr h="{row_h}">{"".join(tcs)}</a:tr>')

    xml = (
        f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{shape_id}" name="Table {shape_id}"/>'
        f'<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
        f'<p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></p:xfrm>'
        f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
        f'<a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>{grid_cols}</a:tblGrid>{"".join(tr_xml)}</a:tbl>'
        f'</a:graphicData></a:graphic></p:graphicFrame>'
    )
    return xml, round(total_h_pt, 2)


def _stdlib_pic_xml(shape_id: int, r_id: str, box: Dict[str, float], name: str) -> str:
    x, y, w, h = _pt_to_emu(box["x_pt"]), _pt_to_emu(box["y_pt"]), _pt_to_emu(box["w_pt"]), _pt_to_emu(box["h_pt"])
    return (
        f'<p:pic><p:nvPicPr><p:cNvPr id="{shape_id}" name="{xml_escape(name)}"/>'
        f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{r_id}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
    )


def _stdlib_notes_xml(notes_text: str) -> str:
    paras = [
        f'<a:p><a:r><a:rPr lang="en-US"/><a:t>{xml_escape(line)}</a:t></a:r></a:p>'
        for line in (notes_text or "").splitlines()
    ] or ['<a:p><a:r><a:rPr lang="en-US"/><a:t></a:t></a:r></a:p>']
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/>'
        f'<p:txBody><a:bodyPr/><a:lstStyle/>{"".join(paras)}</p:txBody></p:sp>'
        '</p:spTree></p:cSld>'
        '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>'
    )


def _build_with_stdlib_ooxml(
    deck_plan: Dict[str, Any],
    output_path: Path,
    template_path: Optional[Path],
    template_info: Optional[Dict[str, Any]],
    font_family: str,
) -> Dict[str, Any]:
    """Pure-stdlib OOXML .pptx writer and template-preserving adapter."""
    slides_spec = deck_plan.get("slides", [])
    slide_w_pt = template_info["slide_width_pt"] if (template_info and template_info.get("valid")) else SLIDE_W_PT_DEFAULT
    slide_h_pt = template_info["slide_height_pt"] if (template_info and template_info.get("valid")) else SLIDE_H_PT_DEFAULT
    adjustments: List[str] = []
    preserved_parts: Dict[str, bytes] = {}
    layout_targets: List[str] = ["../slideLayouts/slideLayout1.xml"]

    if template_path and template_path.exists() and template_info and template_info.get("valid"):
        with zipfile.ZipFile(template_path, "r") as tz:
            for item in tz.namelist():
                if item.startswith(("ppt/theme/", "ppt/slideMasters/", "ppt/slideLayouts/", "ppt/media/", "ppt/tableStyles.xml", "ppt/presProps.xml", "ppt/viewProps.xml")):
                    preserved_parts[item] = tz.read(item)
        if template_info.get("layouts"):
            layout_targets = [f"../{l['part'].removeprefix('ppt/')}" for l in template_info["layouts"]]
        adjustments.append("Preserved template masters, slide layouts, and theme using pure-stdlib OOXML engine.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    recorded_slides: List[Dict[str, Any]] = []
    media_files: Dict[str, bytes] = {}
    media_exts_used = set()
    slide_xml_parts: Dict[str, bytes] = {}
    notes_xml_parts: Dict[str, bytes] = {}
    extra_rels_parts: Dict[str, bytes] = {}
    img_counter = 1

    for idx, spec in enumerate(slides_spec):
        s_num = spec.get("slide_number", idx + 1)
        boxes = _compute_slide_boxes(spec, slide_w_pt, slide_h_pt)
        shapes_meta: List[Dict[str, Any]] = []
        sp_xmls: List[str] = []
        slide_rels = []
        next_sp_id = 2

        # Layout relation
        req_lidx = spec.get("layout_index")
        if isinstance(req_lidx, int) and 0 <= req_lidx < len(layout_targets):
            lay_tgt = layout_targets[req_lidx]
        else:
            lay_tgt = layout_targets[0] if spec.get("role") == "title" else layout_targets[min(1, len(layout_targets) - 1)]
        slide_rels.append(('rId1', 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout', lay_tgt))
        rid_counter = 2

        # Title
        tbox = boxes["title_box"]
        title_text = spec.get("claim_title", "")
        title_font = float(spec.get("title_font_pt", 26.0 if spec.get("role") == "title" else 20.0))
        body_font = float(spec.get("body_font_pt", 15.0 if spec.get("role") == "title" else 13.5))
        sp_xmls.append(_stdlib_sp_xml(next_sp_id, "Title", tbox, [title_text], title_font, "1B365D", font_family, bold=True, ph_type="title"))
        next_sp_id += 1
        shapes_meta.append({"kind": "title", "text": title_text, "font_pt": title_font, **tbox})

        # Body or subtitle
        if spec.get("role") == "title":
            sub_lines = [str(s) for s in (spec.get("bullets") or [spec.get("subtitle", "")]) if str(s).strip()]
            if sub_lines and boxes["subtitle_box"]:
                sbox = boxes["subtitle_box"]
                sp_xmls.append(_stdlib_sp_xml(next_sp_id, "Subtitle", sbox, sub_lines, body_font, "1E293B", font_family, ph_type="subTitle", ph_idx="1"))
                next_sp_id += 1
                shapes_meta.append({"kind": "subtitle", "text": "\n".join(sub_lines), "font_pt": body_font, **sbox})
        else:
            bullets = [str(b) for b in (spec.get("bullets") or []) if str(b).strip()]
            if bullets and boxes["body_box"]:
                bbox = boxes["body_box"]
                sp_xmls.append(_stdlib_sp_xml(next_sp_id, "Content", bbox, bullets, body_font, "1E293B", font_family, bullet=True, ph_type="body", ph_idx="1"))
                next_sp_id += 1
                shapes_meta.append({"kind": "body", "text": "\n".join(bullets), "font_pt": body_font, **bbox})

        # Visual image
        vis = spec.get("visual") or {}
        if vis.get("image_path") and boxes["visual_box"]:
            img_path = Path(vis["image_path"])
            if img_path.exists():
                ext = img_path.suffix.lower().lstrip(".") or "png"
                if ext == "jpg":
                    ext = "jpeg"
                media_exts_used.add(ext)
                m_name = f"ppt/media/image{img_counter}.{ext}"
                img_counter += 1
                media_files[m_name] = img_path.read_bytes()
                dims = find_png_jpeg_size(img_path)
                placed = _fit_box_preserve_aspect(dims[0], dims[1], boxes["visual_box"]) if dims else dict(boxes["visual_box"])
                rid = f"rId{rid_counter}"
                rid_counter += 1
                slide_rels.append((rid, 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/image', f"../media/{posixpath.basename(m_name)}"))
                sp_xmls.append(_stdlib_pic_xml(next_sp_id, rid, placed, vis.get("ref_id") or f"Picture {next_sp_id}"))
                next_sp_id += 1
                shapes_meta.append({"kind": "image", "ref_id": vis.get("ref_id", ""), **placed})
                if boxes["caption_box"] and vis.get("caption_note"):
                    cbox = boxes["caption_box"]
                    sp_xmls.append(_stdlib_sp_xml(next_sp_id, "Caption", cbox, [vis["caption_note"]], 10.5, "64748B", font_family))
                    next_sp_id += 1
                    shapes_meta.append({"kind": "caption", "text": vis["caption_note"], "font_pt": 10.5, **cbox})

        # Table
        tbl_spec = spec.get("table") or {}
        if tbl_spec.get("rows") and boxes["visual_box"]:
            headers = [str(h) for h in tbl_spec.get("headers", [])]
            rows = [[str(c) for c in r] for r in tbl_spec["rows"]]
            tbl_xml, actual_h = _stdlib_table_xml(next_sp_id, boxes["visual_box"], headers, rows, font_family)
            next_sp_id += 1
            sp_xmls.append(tbl_xml)
            vbox = boxes["visual_box"]
            shapes_meta.append({"kind": "table", "n_rows": len(rows) + (1 if headers else 0), "n_cols": max(len(headers), max((len(r) for r in rows), default=1)), "x_pt": vbox["x_pt"], "y_pt": vbox["y_pt"], "w_pt": vbox["w_pt"], "h_pt": actual_h})

        # Footer
        if not template_path:
            fbox = boxes["footer_box"]
            ev_refs = ", ".join(a.get("figure_or_table_id") or f"p.{a.get('page', '?')}" for a in spec.get("evidence_anchors", []) if a)
            footer_str = f"Slide {s_num}/{len(slides_spec)}  |  Source: {ev_refs or 'paper'}"
            sp_xmls.append(_stdlib_sp_xml(next_sp_id, "Footer", fbox, [footer_str], 10.0, "64748B", font_family))
            next_sp_id += 1
            shapes_meta.append({"kind": "footer", "text": footer_str, "font_pt": 10.0, **fbox})

        # Notes slide
        notes_part = f"ppt/notesSlides/notesSlide{s_num}.xml"
        notes_xml_parts[notes_part] = _stdlib_notes_xml(spec.get("speaker_notes", "")).encode("utf-8")
        n_rid = f"rId{rid_counter}"
        slide_rels.append((n_rid, 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide', f"../notesSlides/notesSlide{s_num}.xml"))
        extra_rels_parts[f"ppt/notesSlides/_rels/notesSlide{s_num}.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{s_num}.xml"/>'
            '</Relationships>'
        ).encode("utf-8")

        slide_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            f'{"".join(sp_xmls)}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
        )
        slide_xml_parts[f"ppt/slides/slide{s_num}.xml"] = slide_xml.encode("utf-8")
        rels_items = "".join(f'<Relationship Id="{rid}" Type="{rtype}" Target="{tgt}"/>' for rid, rtype, tgt in slide_rels)
        extra_rels_parts[f"ppt/slides/_rels/slide{s_num}.xml.rels"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels_items}</Relationships>'
        ).encode("utf-8")
        recorded_slides.append({"slide_number": s_num, "shapes": shapes_meta})

    # Minimal clean master/layout/theme if no template
    if not preserved_parts:
        preserved_parts = _default_master_parts(font_family)

    # Assemble presentation.xml & rels & [Content_Types].xml
    sld_ids_xml = "".join(f'<p:sldId id="{256 + i}" r:id="rId{i + 10}"/>' for i in range(len(slides_spec)))
    master_part = sorted(p for p in preserved_parts if p.startswith("ppt/slideMasters/slideMaster") and p.endswith(".xml"))[0]
    theme_part = sorted(p for p in preserved_parts if p.startswith("ppt/theme/theme") and p.endswith(".xml"))[0]
    pres_rels_items = [
        f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="{master_part.removeprefix("ppt/")}"/>',
        f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="{theme_part.removeprefix("ppt/")}"/>',
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/presProps" Target="presProps.xml"/>',
        '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/viewProps" Target="viewProps.xml"/>',
        '<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/tableStyles" Target="tableStyles.xml"/>',
    ]
    for i in range(len(slides_spec)):
        pres_rels_items.append(
            f'<Relationship Id="rId{i + 10}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i + 1}.xml"/>'
        )
    pres_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" saveSubsetFonts="1">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f'<p:sldIdLst>{sld_ids_xml}</p:sldIdLst>'
        f'<p:sldSz cx="{_pt_to_emu(slide_w_pt)}" cy="{_pt_to_emu(slide_h_pt)}" type="screen16x9"/>'
        '<p:notesSz cx="6858000" cy="9144000"/></p:presentation>'
    )
    pres_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(pres_rels_items)}</Relationships>'
    )
    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
        '</Relationships>'
    )

    overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/presProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presProps+xml"/>',
        '<Override PartName="/ppt/viewProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.viewProps+xml"/>',
        '<Override PartName="/ppt/tableStyles.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"/>',
    ]
    for p in sorted(preserved_parts):
        if p.startswith("ppt/slideMasters/") and p.endswith(".xml") and "_rels/" not in p:
            overrides.append(f'<Override PartName="/{p}" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>')
        elif p.startswith("ppt/slideLayouts/") and p.endswith(".xml") and "_rels/" not in p:
            overrides.append(f'<Override PartName="/{p}" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>')
        elif p.startswith("ppt/theme/") and p.endswith(".xml"):
            overrides.append(f'<Override PartName="/{p}" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>')
    for p in sorted(slide_xml_parts):
        overrides.append(f'<Override PartName="/{p}" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
    for p in sorted(notes_xml_parts):
        overrides.append(f'<Override PartName="/{p}" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')

    img_defaults = ""
    for ext in sorted(media_exts_used | {"png", "jpeg"}):
        ct = "image/png" if ext == "png" else "image/jpeg"
        img_defaults += f'<Default Extension="{ext}" ContentType="{ct}"/>'

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'{img_defaults}{"".join(overrides)}</Types>'
    )

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))
        zf.writestr("ppt/presentation.xml", pres_xml.encode("utf-8"))
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels_xml.encode("utf-8"))
        for k, v in preserved_parts.items():
            zf.writestr(k, v)
        for k, v in slide_xml_parts.items():
            zf.writestr(k, v)
        for k, v in notes_xml_parts.items():
            zf.writestr(k, v)
        for k, v in extra_rels_parts.items():
            zf.writestr(k, v)
        for k, v in media_files.items():
            zf.writestr(k, v)

    return {
        "engine": "stdlib-ooxml",
        "output_path": str(output_path),
        "slide_width_pt": slide_w_pt,
        "slide_height_pt": slide_h_pt,
        "slide_count": len(slides_spec),
        "font_family": font_family,
        "adjustments": adjustments,
        "slides_geometry": recorded_slides,
    }


def _default_master_parts(font_family: str) -> Dict[str, bytes]:
    ff = xml_escape(font_family)
    theme = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="AcademicTheme">'
        '<a:themeElements><a:clrScheme name="Academic"><a:dk1><a:srgbClr val="1E293B"/></a:dk1>'
        '<a:lt1><a:srgbClr val="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="1B365D"/></a:dk2>'
        '<a:lt2><a:srgbClr val="F8FAFC"/></a:lt2><a:accent1><a:srgbClr val="0F766E"/></a:accent1>'
        '<a:accent2><a:srgbClr val="2563EB"/></a:accent2><a:accent3><a:srgbClr val="B45309"/></a:accent3>'
        '<a:accent4><a:srgbClr val="475569"/></a:accent4><a:accent5><a:srgbClr val="0284C7"/></a:accent5>'
        '<a:accent6><a:srgbClr val="64748B"/></a:accent6><a:hlink><a:srgbClr val="2563EB"/></a:hlink>'
        '<a:folHlink><a:srgbClr val="7C3AED"/></a:folHlink></a:clrScheme>'
        f'<a:fontScheme name="AcademicFonts"><a:majorFont><a:latin typeface="{ff}"/><a:ea typeface="{ff}"/><a:cs typeface="{ff}"/></a:majorFont>'
        f'<a:minorFont><a:latin typeface="{ff}"/><a:ea typeface="{ff}"/><a:cs typeface="{ff}"/></a:minorFont></a:fontScheme>'
        '<a:fmtScheme name="AcademicFmt"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
        '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
        '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
        '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>'
        '</a:themeElements></a:theme>'
    )
    master = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="lt1"/></p:bgRef></p:bg>'
        '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '</p:spTree></p:cSld>'
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
        'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/><p:sldLayoutId id="2147483650" r:id="rId2"/></p:sldLayoutIdLst>'
        '<p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>'
    )
    master_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout2.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
        '</Relationships>'
    )
    def _layout(name: str, ltype: str) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            f'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="{ltype}">'
            f'<p:cSld name="{name}"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>'
        )
    layout_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
        '</Relationships>'
    )
    return {
        "ppt/theme/theme1.xml": theme.encode("utf-8"),
        "ppt/slideMasters/slideMaster1.xml": master.encode("utf-8"),
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": master_rels.encode("utf-8"),
        "ppt/slideLayouts/slideLayout1.xml": _layout("Title Slide", "title").encode("utf-8"),
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": layout_rels.encode("utf-8"),
        "ppt/slideLayouts/slideLayout2.xml": _layout("Title and Content", "obj").encode("utf-8"),
        "ppt/slideLayouts/_rels/slideLayout2.xml.rels": layout_rels.encode("utf-8"),
        "ppt/presProps.xml": b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:presPr xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>',
        "ppt/viewProps.xml": b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:viewPr xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>',
        "ppt/tableStyles.xml": b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<a:tblStyleLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" def="{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"/>',
    }


def build_pptx(
    deck_plan: Dict[str, Any],
    output_path: Path,
    template_path: Optional[Path] = None,
    template_info: Optional[Dict[str, Any]] = None,
    system_fonts: Optional[Dict[str, Any]] = None,
    engine: str = "auto",
) -> Dict[str, Any]:
    """Build or adapt an editable .pptx file using python-pptx or pure-stdlib OOXML fallback."""
    font_family = _choose_font_family(template_info, system_fonts)
    use_python_pptx = False
    if engine == "python-pptx":
        use_python_pptx = True
    elif engine == "auto":
        try:
            import pptx  # noqa: F401
            use_python_pptx = True
        except ImportError:
            use_python_pptx = False

    if use_python_pptx:
        return _build_with_python_pptx(deck_plan, output_path, template_path, template_info, font_family)
    return _build_with_stdlib_ooxml(deck_plan, output_path, template_path, template_info, font_family)
