#!/usr/bin/env python3
"""Pure-stdlib OOXML (.pptx) inspection, generation, template-inheritance, and surgical editing engine.

Uses Python standard library (zipfile + xml.etree.ElementTree) as the primary guaranteed backend
and optionally validates/interoperates with python-pptx when installed.
"""
import sys

sys.dont_write_bytecode = True

import io
import re
import struct
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

try:
    import pptx as _python_pptx  # type: ignore
    HAS_PYTHON_PPTX = True
except Exception:
    _python_pptx = None
    HAS_PYTHON_PPTX = False

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

SLIDE_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
LAYOUT_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
MASTER_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
NOTES_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
NOTES_MASTER_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster"
THEME_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
IMAGE_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"

SLIDE_CT = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
NOTES_CT = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
NOTES_MASTER_CT = "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"

EMU_PER_INCH = 914400
EMU_PER_PT = 12700

STANDARD_NS = {
    "p": P_NS,
    "a": A_NS,
    "r": R_NS,
    "rel": REL_NS,
    "ct": CT_NS,
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "p14": "http://schemas.microsoft.com/office/powerpoint/2010/main",
    "p15": "http://schemas.microsoft.com/office/powerpoint/2012/main",
    "a14": "http://schemas.microsoft.com/office/drawing/2010/main",
    "a16": "http://schemas.microsoft.com/office/drawing/2014/main",
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
    "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
    "vt": "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes",
}
for _pfx, _uri in STANDARD_NS.items():
    if _pfx not in ("rel", "ct"):
        ET.register_namespace(_pfx, _uri)


def _register_xml_namespaces(raw_xml: bytes, default_ns: Optional[str] = None) -> None:
    text = raw_xml.decode("utf-8", errors="ignore")
    if default_ns:
        ET.register_namespace("", default_ns)
    for pfx, uri in re.findall(r'xmlns:([A-Za-z_][A-Za-z0-9_.-]*)="([^"]+)"', text):
        try:
            ET.register_namespace(pfx, uri)
        except ValueError:
            pass


def _serialize_xml(root: ET.Element, default_ns: Optional[str] = None) -> bytes:
    if default_ns:
        ET.register_namespace("", default_ns)
    for pfx, uri in STANDARD_NS.items():
        if pfx not in ("rel", "ct"):
            ET.register_namespace(pfx, uri)
    buf = io.BytesIO()
    tree = ET.ElementTree(root)
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    return buf.getvalue()


def _qn(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def _resolve_rel_target(base_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    base_dir = Path(base_part).parent
    combined = (base_dir / target).as_posix()
    parts: List[str] = []
    for seg in combined.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
        else:
            parts.append(seg)
    return "/".join(parts)


def _rels_path_for(part: str) -> str:
    p = Path(part)
    if p.parent == Path("."):
        return f"_rels/{p.name}.rels"
    return f"{p.parent.as_posix()}/_rels/{p.name}.rels"


def _relative_target(from_part: str, to_part: str) -> str:
    from_segs = Path(from_part).parent.as_posix().split("/")
    if from_segs == ["."]:
        from_segs = []
    to_segs = to_part.split("/")
    i = 0
    while i < len(from_segs) and i < len(to_segs) and from_segs[i] == to_segs[i]:
        i += 1
    up = [".."] * (len(from_segs) - i)
    return "/".join(up + to_segs[i:])


def read_image_size(data: bytes, ext: str = "") -> Optional[Tuple[int, int]]:
    """Return (width_px, height_px) for PNG/JPEG/GIF/BMP/SVG using stdlib only."""
    if not data:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return (int(w), int(h)) if w > 0 and h > 0 else None
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        w, h = struct.unpack("<HH", data[6:10])
        return (int(w), int(h)) if w > 0 and h > 0 else None
    if data[:2] == b"\xff\xd8":
        idx = 2
        while idx + 4 < len(data):
            if data[idx] != 0xFF:
                idx += 1
                continue
            marker = data[idx + 1]
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                idx += 2
                continue
            if idx + 4 > len(data):
                break
            seg_len = struct.unpack(">H", data[idx + 2 : idx + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if idx + 9 <= len(data):
                    h, w = struct.unpack(">HH", data[idx + 5 : idx + 9])
                    return (int(w), int(h)) if w > 0 and h > 0 else None
            idx += 2 + max(seg_len, 2)
        return None
    if ext.lower() == ".svg" or b"<svg" in data[:512].lower():
        txt = data[:4096].decode("utf-8", errors="ignore")
        vb = re.search(r'viewBox=["\']\s*[\d.-]+\s+[\d.-]+\s+([\d.]+)\s+([\d.]+)', txt)
        if vb:
            return (max(1, int(float(vb.group(1)))), max(1, int(float(vb.group(2)))))
        wm = re.search(r'\bwidth=["\']([\d.]+)', txt)
        hm = re.search(r'\bheight=["\']([\d.]+)', txt)
        if wm and hm:
            return (max(1, int(float(wm.group(1)))), max(1, int(float(hm.group(1)))))
    return None


def _parse_rels(entries: Dict[str, bytes], part: str) -> List[Dict[str, str]]:
    rp = _rels_path_for(part)
    if rp not in entries:
        return []
    root = ET.fromstring(entries[rp])
    out: List[Dict[str, str]] = []
    for rel in root:
        if rel.tag.endswith("Relationship"):
            out.append(
                {
                    "id": rel.attrib.get("Id", ""),
                    "type": rel.attrib.get("Type", ""),
                    "target": rel.attrib.get("Target", ""),
                    "target_mode": rel.attrib.get("TargetMode", ""),
                    "resolved": _resolve_rel_target(part, rel.attrib.get("Target", ""))
                    if rel.attrib.get("TargetMode", "") != "External"
                    else rel.attrib.get("Target", ""),
                }
            )
    return out


def _extract_xfrm(elem: Optional[ET.Element]) -> Optional[Tuple[int, int, int, int]]:
    if elem is None:
        return None
    xfrm = elem.find(_qn(A_NS, "xfrm"))
    if xfrm is None:
        sp_pr = elem.find(_qn(P_NS, "spPr"))
        if sp_pr is not None:
            xfrm = sp_pr.find(_qn(A_NS, "xfrm"))
    if xfrm is None:
        xfrm = elem.find(_qn(P_NS, "xfrm"))
    if xfrm is None:
        return None
    off = xfrm.find(_qn(A_NS, "off"))
    ext = xfrm.find(_qn(A_NS, "ext"))
    if off is None or ext is None:
        return None
    try:
        return (
            int(off.attrib.get("x", "0")),
            int(off.attrib.get("y", "0")),
            int(ext.attrib.get("cx", "0")),
            int(ext.attrib.get("cy", "0")),
        )
    except ValueError:
        return None


def _extract_color_hex(elem: Optional[ET.Element], theme_colors: Dict[str, str]) -> Optional[str]:
    if elem is None:
        return None
    srgb = elem.find(f".//{_qn(A_NS, 'srgbClr')}")
    if srgb is not None and "val" in srgb.attrib:
        return srgb.attrib["val"].upper()
    scheme = elem.find(f".//{_qn(A_NS, 'schemeClr')}")
    if scheme is not None and "val" in scheme.attrib:
        key = scheme.attrib["val"]
        return theme_colors.get(key)
    return None


def _extract_txbody(tx_body: Optional[ET.Element], theme_colors: Dict[str, str]) -> Dict[str, Any]:
    if tx_body is None:
        return {"text": "", "paragraphs": [], "font_sizes_pt": [], "fonts": [], "colors": []}
    paras: List[Dict[str, Any]] = []
    sizes: List[float] = []
    fonts: List[str] = []
    colors: List[str] = []
    for p in tx_body.findall(_qn(A_NS, "p")):
        p_pr = p.find(_qn(A_NS, "pPr"))
        lvl = int(p_pr.attrib.get("lvl", "0")) if p_pr is not None and p_pr.attrib.get("lvl", "").isdigit() else 0
        runs_text: List[str] = []
        for child in p:
            tag = child.tag
            if tag in (_qn(A_NS, "r"), _qn(A_NS, "fld")):
                t_el = child.find(_qn(A_NS, "t"))
                txt = t_el.text or "" if t_el is not None else ""
                runs_text.append(txt)
                r_pr = child.find(_qn(A_NS, "rPr"))
                if r_pr is not None:
                    if "sz" in r_pr.attrib:
                        try:
                            sizes.append(int(r_pr.attrib["sz"]) / 100.0)
                        except ValueError:
                            pass
                    latin = r_pr.find(_qn(A_NS, "latin"))
                    ea = r_pr.find(_qn(A_NS, "ea"))
                    for fnode in (latin, ea):
                        if fnode is not None and fnode.attrib.get("typeface"):
                            fonts.append(fnode.attrib["typeface"])
                    solid = r_pr.find(_qn(A_NS, "solidFill"))
                    c_hex = _extract_color_hex(solid, theme_colors)
                    if c_hex:
                        colors.append(c_hex)
            elif tag == _qn(A_NS, "br"):
                runs_text.append("\n")
        if p_pr is not None:
            def_rpr = p_pr.find(_qn(A_NS, "defRPr"))
            if def_rpr is not None and "sz" in def_rpr.attrib:
                try:
                    sizes.append(int(def_rpr.attrib["sz"]) / 100.0)
                except ValueError:
                    pass
        p_txt = "".join(runs_text)
        paras.append({"text": p_txt, "level": lvl})
    full_text = "\n".join(p["text"] for p in paras).strip()
    return {
        "text": full_text,
        "paragraphs": paras,
        "font_sizes_pt": sizes,
        "fonts": sorted(set(fonts)),
        "colors": sorted(set(colors)),
    }


def _parse_theme(entries: Dict[str, bytes]) -> Dict[str, Any]:
    theme_parts = sorted(k for k in entries if re.match(r"^ppt/theme/theme\d+\.xml$", k))
    colors: Dict[str, str] = {
        "dk1": "000000",
        "lt1": "FFFFFF",
        "dk2": "1B365D",
        "lt2": "F8FAFC",
        "accent1": "0F766E",
        "accent2": "2563EB",
        "tx1": "000000",
        "bg1": "FFFFFF",
        "tx2": "1B365D",
        "bg2": "F8FAFC",
    }
    major_font = "Calibri"
    minor_font = "Calibri"
    if theme_parts:
        root = ET.fromstring(entries[theme_parts[0]])
        clr_scheme = root.find(f".//{_qn(A_NS, 'clrScheme')}")
        if clr_scheme is not None:
            for ch in clr_scheme:
                cname = ch.tag.split("}")[-1]
                srgb = ch.find(_qn(A_NS, "srgbClr"))
                sys_clr = ch.find(_qn(A_NS, "sysClr"))
                if srgb is not None and "val" in srgb.attrib:
                    colors[cname] = srgb.attrib["val"].upper()
                elif sys_clr is not None and "lastClr" in sys_clr.attrib:
                    colors[cname] = sys_clr.attrib["lastClr"].upper()
        colors.setdefault("tx1", colors.get("dk1", "000000"))
        colors.setdefault("bg1", colors.get("lt1", "FFFFFF"))
        colors.setdefault("tx2", colors.get("dk2", "1B365D"))
        colors.setdefault("bg2", colors.get("lt2", "F8FAFC"))
        maj = root.find(f".//{_qn(A_NS, 'majorFont')}/{_qn(A_NS, 'latin')}")
        min_f = root.find(f".//{_qn(A_NS, 'minorFont')}/{_qn(A_NS, 'latin')}")
        if maj is not None and maj.attrib.get("typeface"):
            major_font = maj.attrib["typeface"]
        if min_f is not None and min_f.attrib.get("typeface"):
            minor_font = min_f.attrib["typeface"]
    return {"colors": colors, "major_font": major_font, "minor_font": minor_font}


def _collect_placeholders(root: ET.Element, theme_colors: Dict[str, str]) -> List[Dict[str, Any]]:
    sp_tree = root.find(f".//{_qn(P_NS, 'spTree')}")
    if sp_tree is None:
        return []
    phs: List[Dict[str, Any]] = []
    for sp in sp_tree.findall(_qn(P_NS, "sp")):
        nv = sp.find(_qn(P_NS, "nvSpPr"))
        c_nv = nv.find(_qn(P_NS, "cNvPr")) if nv is not None else None
        nv_pr = nv.find(_qn(P_NS, "nvPr")) if nv is not None else None
        ph = nv_pr.find(_qn(P_NS, "ph")) if nv_pr is not None else None
        if ph is None:
            continue
        bbox = _extract_xfrm(sp)
        tx = _extract_txbody(sp.find(_qn(P_NS, "txBody")), theme_colors)
        phs.append(
            {
                "name": c_nv.attrib.get("name", "") if c_nv is not None else "",
                "type": ph.attrib.get("type", "body"),
                "idx": ph.attrib.get("idx", ""),
                "bbox_emu": list(bbox) if bbox else None,
                "default_font_sizes_pt": tx["font_sizes_pt"],
            }
        )
    return phs


def inspect_pptx_bytes(raw_bytes: bytes) -> Dict[str, Any]:
    """Inspect an in-memory .pptx ZIP archive."""
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        entries = {name: zf.read(name) for name in zf.namelist()}
    return _inspect_entries(entries)


def inspect_pptx(pptx_path: Path) -> Dict[str, Any]:
    """Inspect any .pptx file using pure stdlib ZIP + XML."""
    with zipfile.ZipFile(pptx_path, "r") as zf:
        entries = {name: zf.read(name) for name in zf.namelist()}
    return _inspect_entries(entries)


def _inspect_entries(entries: Dict[str, bytes]) -> Dict[str, Any]:

    pres_root = ET.fromstring(entries["ppt/presentation.xml"])
    sld_sz = pres_root.find(_qn(P_NS, "sldSz"))
    cx = int(sld_sz.attrib.get("cx", str(12192000))) if sld_sz is not None else 12192000
    cy = int(sld_sz.attrib.get("cy", str(6858000))) if sld_sz is not None else 6858000
    sz_type = sld_sz.attrib.get("type", "screen16x9") if sld_sz is not None else "screen16x9"

    theme = _parse_theme(entries)
    theme_colors = theme["colors"]
    pres_rels = _parse_rels(entries, "ppt/presentation.xml")
    pres_rel_by_id = {r["id"]: r for r in pres_rels}

    masters: Dict[str, Dict[str, Any]] = {}
    layouts: Dict[str, Dict[str, Any]] = {}
    for name in sorted(entries):
        if re.match(r"^ppt/slideMasters/slideMaster\d+\.xml$", name):
            m_root = ET.fromstring(entries[name])
            masters[name] = {
                "part": name,
                "placeholders": _collect_placeholders(m_root, theme_colors),
            }
        elif re.match(r"^ppt/slideLayouts/slideLayout\d+\.xml$", name):
            l_root = ET.fromstring(entries[name])
            c_sld = l_root.find(_qn(P_NS, "cSld"))
            l_name = c_sld.attrib.get("name", "") if c_sld is not None else ""
            l_type = l_root.attrib.get("type", "")
            l_rels = _parse_rels(entries, name)
            master_part = next((r["resolved"] for r in l_rels if r["type"] == MASTER_REL_TYPE), "")
            phs = _collect_placeholders(l_root, theme_colors)
            # Inherit missing placeholder bbox from master
            m_phs = masters.get(master_part, {}).get("placeholders", [])
            for ph in phs:
                if ph["bbox_emu"] is None:
                    for mph in m_phs:
                        if mph["type"] == ph["type"] or (ph["type"] in ("body", "obj") and mph["type"] == "body"):
                            ph["bbox_emu"] = mph["bbox_emu"]
                            break
            layouts[name] = {
                "part": name,
                "name": l_name or Path(name).stem,
                "type": l_type,
                "master_part": master_part,
                "placeholders": phs,
            }

    slides_info: List[Dict[str, Any]] = []
    sld_id_lst = pres_root.find(_qn(P_NS, "sldIdLst"))
    sld_ids = sld_id_lst.findall(_qn(P_NS, "sldId")) if sld_id_lst is not None else []

    for idx, sld_id in enumerate(sld_ids, start=1):
        rid = sld_id.attrib.get(_qn(R_NS, "id"), "")
        rel = pres_rel_by_id.get(rid)
        if not rel:
            continue
        s_part = rel["resolved"]
        if s_part not in entries:
            continue
        s_root = ET.fromstring(entries[s_part])
        s_rels = _parse_rels(entries, s_part)
        s_rel_by_id = {r["id"]: r for r in s_rels}
        layout_part = next((r["resolved"] for r in s_rels if r["type"] == LAYOUT_REL_TYPE), "")
        layout_meta = layouts.get(layout_part, {})
        notes_part = next((r["resolved"] for r in s_rels if r["type"] == NOTES_REL_TYPE), "")
        notes_text = ""
        if notes_part and notes_part in entries:
            n_root = ET.fromstring(entries[notes_part])
            n_parts: List[str] = []
            for sp in n_root.findall(f".//{_qn(P_NS, 'sp')}"):
                nv = sp.find(_qn(P_NS, "nvSpPr"))
                nv_pr = nv.find(_qn(P_NS, "nvPr")) if nv is not None else None
                ph = nv_pr.find(_qn(P_NS, "ph")) if nv_pr is not None else None
                if ph is not None and ph.attrib.get("type") == "body":
                    tx = _extract_txbody(sp.find(_qn(P_NS, "txBody")), theme_colors)
                    if tx["text"]:
                        n_parts.append(tx["text"])
            notes_text = "\n".join(n_parts).strip()

        # Slide background color
        bg_color = theme_colors.get("bg1", "FFFFFF")
        bg_pr = s_root.find(f".//{_qn(P_NS, 'cSld')}/{_qn(P_NS, 'bg')}/{_qn(P_NS, 'bgPr')}")
        if bg_pr is not None:
            bc = _extract_color_hex(bg_pr.find(_qn(A_NS, "solidFill")), theme_colors)
            if bc:
                bg_color = bc

        shapes: List[Dict[str, Any]] = []
        sp_tree = s_root.find(f".//{_qn(P_NS, 'spTree')}")
        if sp_tree is not None:
            l_phs = layout_meta.get("placeholders", [])
            for child in sp_tree:
                tag = child.tag
                if tag == _qn(P_NS, "sp"):
                    nv = child.find(_qn(P_NS, "nvSpPr"))
                    c_nv = nv.find(_qn(P_NS, "cNvPr")) if nv is not None else None
                    nv_pr = nv.find(_qn(P_NS, "nvPr")) if nv is not None else None
                    ph = nv_pr.find(_qn(P_NS, "ph")) if nv_pr is not None else None
                    ph_type = ph.attrib.get("type", "") if ph is not None else ""
                    ph_idx = ph.attrib.get("idx", "") if ph is not None else ""
                    bbox = _extract_xfrm(child)
                    if bbox is None and ph is not None:
                        for lph in l_phs:
                            if (ph_idx and lph["idx"] == ph_idx) or (ph_type and lph["type"] == ph_type):
                                if lph["bbox_emu"]:
                                    bbox = tuple(lph["bbox_emu"])  # type: ignore
                                    break
                    sp_pr = child.find(_qn(P_NS, "spPr"))
                    fill_hex = _extract_color_hex(
                        sp_pr.find(_qn(A_NS, "solidFill")) if sp_pr is not None else None,
                        theme_colors,
                    )
                    tx = _extract_txbody(child.find(_qn(P_NS, "txBody")), theme_colors)
                    shapes.append(
                        {
                            "kind": "placeholder" if ph is not None else "shape",
                            "id": c_nv.attrib.get("id", "") if c_nv is not None else "",
                            "name": c_nv.attrib.get("name", "") if c_nv is not None else "",
                            "ph_type": ph_type,
                            "ph_idx": ph_idx,
                            "bbox_emu": list(bbox) if bbox else None,
                            "fill_hex": fill_hex,
                            "text": tx["text"],
                            "paragraphs": tx["paragraphs"],
                            "font_sizes_pt": tx["font_sizes_pt"],
                            "fonts": tx["fonts"],
                            "text_colors": tx["colors"],
                        }
                    )
                elif tag == _qn(P_NS, "pic"):
                    nv = child.find(_qn(P_NS, "nvPicPr"))
                    c_nv = nv.find(_qn(P_NS, "cNvPr")) if nv is not None else None
                    blip = child.find(f".//{_qn(A_NS, 'blip')}")
                    embed_rid = blip.attrib.get(_qn(R_NS, "embed"), "") if blip is not None else ""
                    media_part = s_rel_by_id.get(embed_rid, {}).get("resolved", "")
                    media_bytes = entries.get(media_part, b"")
                    px_size = read_image_size(media_bytes, Path(media_part).suffix) if media_bytes else None
                    bbox = _extract_xfrm(child)
                    shapes.append(
                        {
                            "kind": "picture",
                            "id": c_nv.attrib.get("id", "") if c_nv is not None else "",
                            "name": c_nv.attrib.get("name", "") if c_nv is not None else "",
                            "bbox_emu": list(bbox) if bbox else None,
                            "media_part": media_part,
                            "media_bytes": len(media_bytes),
                            "pixel_size": list(px_size) if px_size else None,
                        }
                    )
                elif tag == _qn(P_NS, "graphicFrame"):
                    nv = child.find(_qn(P_NS, "nvGraphicFramePr"))
                    c_nv = nv.find(_qn(P_NS, "cNvPr")) if nv is not None else None
                    bbox = _extract_xfrm(child)
                    tbl = child.find(f".//{_qn(A_NS, 'tbl')}")
                    rows_data: List[List[str]] = []
                    if tbl is not None:
                        for tr in tbl.findall(_qn(A_NS, "tr")):
                            row_cells: List[str] = []
                            for tc in tr.findall(_qn(A_NS, "tc")):
                                cell_tx = _extract_txbody(tc.find(_qn(A_NS, "txBody")), theme_colors)
                                row_cells.append(cell_tx["text"])
                            rows_data.append(row_cells)
                    shapes.append(
                        {
                            "kind": "table" if tbl is not None else "graphic",
                            "id": c_nv.attrib.get("id", "") if c_nv is not None else "",
                            "name": c_nv.attrib.get("name", "") if c_nv is not None else "",
                            "bbox_emu": list(bbox) if bbox else None,
                            "rows": rows_data,
                        }
                    )

        slides_info.append(
            {
                "slide_index": idx,
                "slide_id": sld_id.attrib.get("id", ""),
                "slide_part": s_part,
                "layout_part": layout_part,
                "layout_name": layout_meta.get("name", ""),
                "bg_hex": bg_color,
                "notes": notes_text,
                "shapes": shapes,
            }
        )

    return {
        "slide_size_emu": {"cx": cx, "cy": cy, "type": sz_type},
        "slide_size_in": {"width": round(cx / EMU_PER_INCH, 4), "height": round(cy / EMU_PER_INCH, 4)},
        "theme": theme,
        "masters": list(masters.values()),
        "layouts": list(layouts.values()),
        "slide_count": len(slides_info),
        "slides": slides_info,
    }


def _make_sp_tree_header() -> List[ET.Element]:
    nv_grp = ET.Element(_qn(P_NS, "nvGrpSpPr"))
    ET.SubElement(nv_grp, _qn(P_NS, "cNvPr"), {"id": "1", "name": ""})
    ET.SubElement(nv_grp, _qn(P_NS, "cNvGrpSpPr"))
    ET.SubElement(nv_grp, _qn(P_NS, "nvPr"))
    grp_pr = ET.Element(_qn(P_NS, "grpSpPr"))
    xfrm = ET.SubElement(grp_pr, _qn(A_NS, "xfrm"))
    ET.SubElement(xfrm, _qn(A_NS, "off"), {"x": "0", "y": "0"})
    ET.SubElement(xfrm, _qn(A_NS, "ext"), {"cx": "0", "cy": "0"})
    ET.SubElement(xfrm, _qn(A_NS, "chOff"), {"x": "0", "y": "0"})
    ET.SubElement(xfrm, _qn(A_NS, "chExt"), {"cx": "0", "cy": "0"})
    return [nv_grp, grp_pr]


def _make_placeholder_sp(
    shape_id: int,
    name: str,
    ph_type: str,
    ph_idx: Optional[str],
    bbox: Tuple[int, int, int, int],
    paragraphs: List[Dict[str, Any]],
    font_name: str = "Arial",
    default_size_pt: float = 18.0,
    default_color: str = "1E293B",
    bold_default: bool = False,
    align: str = "l",
    fill_hex: Optional[str] = None,
) -> ET.Element:
    sp = ET.Element(_qn(P_NS, "sp"))
    nv = ET.SubElement(sp, _qn(P_NS, "nvSpPr"))
    ET.SubElement(nv, _qn(P_NS, "cNvPr"), {"id": str(shape_id), "name": name})
    c_nv_sp = ET.SubElement(nv, _qn(P_NS, "cNvSpPr"))
    ET.SubElement(c_nv_sp, _qn(A_NS, "spLocks"), {"noGrp": "1"})
    nv_pr = ET.SubElement(nv, _qn(P_NS, "nvPr"))
    if ph_type:
        ph_attr = {"type": ph_type}
        if ph_idx is not None and ph_idx != "":
            ph_attr["idx"] = str(ph_idx)
        ET.SubElement(nv_pr, _qn(P_NS, "ph"), ph_attr)
    sp_pr = ET.SubElement(sp, _qn(P_NS, "spPr"))
    x, y, cx, cy = bbox
    xfrm = ET.SubElement(sp_pr, _qn(A_NS, "xfrm"))
    ET.SubElement(xfrm, _qn(A_NS, "off"), {"x": str(x), "y": str(y)})
    ET.SubElement(xfrm, _qn(A_NS, "ext"), {"cx": str(cx), "cy": str(cy)})
    prst = ET.SubElement(sp_pr, _qn(A_NS, "prstGeom"), {"prst": "rect"})
    ET.SubElement(prst, _qn(A_NS, "avLst"))
    if fill_hex:
        sf = ET.SubElement(sp_pr, _qn(A_NS, "solidFill"))
        ET.SubElement(sf, _qn(A_NS, "srgbClr"), {"val": fill_hex.lstrip("#").upper()})
    else:
        ET.SubElement(sp_pr, _qn(A_NS, "noFill"))

    tx_body = ET.SubElement(sp, _qn(P_NS, "txBody"))
    ET.SubElement(tx_body, _qn(A_NS, "bodyPr"), {"wrap": "square", "lIns": "91440", "tIns": "45720", "rIns": "91440", "bIns": "45720"})
    ET.SubElement(tx_body, _qn(A_NS, "lstStyle"))

    if not paragraphs:
        paragraphs = [{"text": "", "level": 0}]
    for p_item in paragraphs:
        p = ET.SubElement(tx_body, _qn(A_NS, "p"))
        lvl = int(p_item.get("level", 0))
        p_attr: Dict[str, str] = {"algn": p_item.get("align", align)}
        if lvl > 0:
            p_attr["lvl"] = str(lvl)
        p_pr = ET.SubElement(p, _qn(A_NS, "pPr"), p_attr)
        if p_item.get("bullet"):
            ET.SubElement(p_pr, _qn(A_NS, "buChar"), {"char": "•"})
        else:
            ET.SubElement(p_pr, _qn(A_NS, "buNone"))
        r = ET.SubElement(p, _qn(A_NS, "r"))
        sz = float(p_item.get("font_size_pt", default_size_pt))
        is_bold = bool(p_item.get("bold", bold_default))
        clr = str(p_item.get("color_hex", default_color)).lstrip("#").upper()
        r_pr = ET.SubElement(
            r,
            _qn(A_NS, "rPr"),
            {"lang": "en-US", "sz": str(int(round(sz * 100))), "b": "1" if is_bold else "0", "dirty": "0"},
        )
        sf = ET.SubElement(r_pr, _qn(A_NS, "solidFill"))
        ET.SubElement(sf, _qn(A_NS, "srgbClr"), {"val": clr})
        ET.SubElement(r_pr, _qn(A_NS, "latin"), {"typeface": font_name})
        ET.SubElement(r_pr, _qn(A_NS, "ea"), {"typeface": font_name})
        t_el = ET.SubElement(r, _qn(A_NS, "t"))
        t_el.text = str(p_item.get("text", ""))
        ET.SubElement(p, _qn(A_NS, "endParaRPr"), {"lang": "en-US", "sz": str(int(round(sz * 100)))})
    return sp


def _make_pic_elem(
    shape_id: int,
    name: str,
    r_id: str,
    bbox: Tuple[int, int, int, int],
) -> ET.Element:
    pic = ET.Element(_qn(P_NS, "pic"))
    nv = ET.SubElement(pic, _qn(P_NS, "nvPicPr"))
    ET.SubElement(nv, _qn(P_NS, "cNvPr"), {"id": str(shape_id), "name": name})
    c_nv_pic = ET.SubElement(nv, _qn(P_NS, "cNvPicPr"))
    ET.SubElement(c_nv_pic, _qn(A_NS, "picLocks"), {"noChangeAspect": "1"})
    ET.SubElement(nv, _qn(P_NS, "nvPr"))
    blip_fill = ET.SubElement(pic, _qn(P_NS, "blipFill"))
    ET.SubElement(blip_fill, _qn(A_NS, "blip"), {_qn(R_NS, "embed"): r_id})
    stretch = ET.SubElement(blip_fill, _qn(A_NS, "stretch"))
    ET.SubElement(stretch, _qn(A_NS, "fillRect"))
    sp_pr = ET.SubElement(pic, _qn(P_NS, "spPr"))
    x, y, cx, cy = bbox
    xfrm = ET.SubElement(sp_pr, _qn(A_NS, "xfrm"))
    ET.SubElement(xfrm, _qn(A_NS, "off"), {"x": str(x), "y": str(y)})
    ET.SubElement(xfrm, _qn(A_NS, "ext"), {"cx": str(cx), "cy": str(cy)})
    prst = ET.SubElement(sp_pr, _qn(A_NS, "prstGeom"), {"prst": "rect"})
    ET.SubElement(prst, _qn(A_NS, "avLst"))
    return pic


def _make_table_elem(
    shape_id: int,
    name: str,
    headers: List[str],
    rows: List[List[str]],
    bbox: Tuple[int, int, int, int],
    font_name: str = "Arial",
    header_bg: str = "1B365D",
    body_bg: str = "F8FAFC",
) -> ET.Element:
    all_rows = ([headers] if headers else []) + list(rows)
    if not all_rows:
        all_rows = [[""]]
    ncols = max(len(r) for r in all_rows)
    nrows = len(all_rows)
    x, y, cx, cy = bbox
    col_w = max(1, cx // ncols)
    row_h = max(274320, cy // max(1, nrows))

    gf = ET.Element(_qn(P_NS, "graphicFrame"))
    nv = ET.SubElement(gf, _qn(P_NS, "nvGraphicFramePr"))
    ET.SubElement(nv, _qn(P_NS, "cNvPr"), {"id": str(shape_id), "name": name})
    c_nv_gf = ET.SubElement(nv, _qn(P_NS, "cNvGraphicFramePr"))
    ET.SubElement(c_nv_gf, _qn(A_NS, "graphicFrameLocks"), {"noGrp": "1"})
    ET.SubElement(nv, _qn(P_NS, "nvPr"))

    xfrm = ET.SubElement(gf, _qn(P_NS, "xfrm"))
    ET.SubElement(xfrm, _qn(A_NS, "off"), {"x": str(x), "y": str(y)})
    ET.SubElement(xfrm, _qn(A_NS, "ext"), {"cx": str(cx), "cy": str(row_h * nrows)})

    graphic = ET.SubElement(gf, _qn(A_NS, "graphic"))
    gdata = ET.SubElement(graphic, _qn(A_NS, "graphicData"), {"uri": "http://schemas.openxmlformats.org/drawingml/2006/table"})
    tbl = ET.SubElement(gdata, _qn(A_NS, "tbl"))
    ET.SubElement(tbl, _qn(A_NS, "tblPr"), {"firstRow": "1", "bandRow": "1"})
    grid = ET.SubElement(tbl, _qn(A_NS, "tblGrid"))
    for _ in range(ncols):
        ET.SubElement(grid, _qn(A_NS, "gridCol"), {"w": str(col_w)})

    for r_idx, r_vals in enumerate(all_rows):
        tr = ET.SubElement(tbl, _qn(A_NS, "tr"), {"h": str(row_h)})
        is_header = bool(headers) and r_idx == 0
        for c_idx in range(ncols):
            val = str(r_vals[c_idx]) if c_idx < len(r_vals) else ""
            tc = ET.SubElement(tr, _qn(A_NS, "tc"))
            tx_body = ET.SubElement(tc, _qn(A_NS, "txBody"))
            ET.SubElement(tx_body, _qn(A_NS, "bodyPr"))
            ET.SubElement(tx_body, _qn(A_NS, "lstStyle"))
            p = ET.SubElement(tx_body, _qn(A_NS, "p"))
            r = ET.SubElement(p, _qn(A_NS, "r"))
            r_pr = ET.SubElement(
                r,
                _qn(A_NS, "rPr"),
                {"lang": "en-US", "sz": "1100", "b": "1" if is_header else "0", "dirty": "0"},
            )
            sf = ET.SubElement(r_pr, _qn(A_NS, "solidFill"))
            ET.SubElement(sf, _qn(A_NS, "srgbClr"), {"val": "FFFFFF" if is_header else "1E293B"})
            ET.SubElement(r_pr, _qn(A_NS, "latin"), {"typeface": font_name})
            ET.SubElement(r_pr, _qn(A_NS, "ea"), {"typeface": font_name})
            t_el = ET.SubElement(r, _qn(A_NS, "t"))
            t_el.text = val
            tc_pr = ET.SubElement(tc, _qn(A_NS, "tcPr"))
            bg = header_bg if is_header else (body_bg if r_idx % 2 == 1 else "FFFFFF")
            fill = ET.SubElement(tc_pr, _qn(A_NS, "solidFill"))
            ET.SubElement(fill, _qn(A_NS, "srgbClr"), {"val": bg})
    return gf


def create_builtin_template_bytes() -> bytes:
    """Create a valid 16:9 widescreen academic PPTX template using Python stdlib only."""
    cx, cy = 12192000, 6858000  # 13.333 in x 7.5 in

    def build_layout(name: str, ltype: str, phs: List[Tuple[int, str, str, Optional[str], Tuple[int, int, int, int], float, bool, str]]) -> bytes:
        root = ET.Element(_qn(P_NS, "sldLayout"), {"type": ltype, "preserve": "1"})
        c_sld = ET.SubElement(root, _qn(P_NS, "cSld"), {"name": name})
        sp_tree = ET.SubElement(c_sld, _qn(P_NS, "spTree"))
        for el in _make_sp_tree_header():
            sp_tree.append(el)
        for sid, sname, ptype, pidx, bbox, fsz, bold, clr in phs:
            sp_tree.append(
                _make_placeholder_sp(
                    sid,
                    sname,
                    ptype,
                    pidx,
                    bbox,
                    [{"text": "", "level": 0, "font_size_pt": fsz, "bold": bold, "color_hex": clr}],
                    default_size_pt=fsz,
                    default_color=clr,
                    bold_default=bold,
                )
            )
        clr_map = ET.SubElement(root, _qn(P_NS, "clrMapOvr"))
        ET.SubElement(clr_map, _qn(A_NS, "masterClrMapping"))
        return _serialize_xml(root)

    # Master
    master_root = ET.Element(_qn(P_NS, "sldMaster"))
    m_csld = ET.SubElement(master_root, _qn(P_NS, "cSld"))
    m_bg = ET.SubElement(m_csld, _qn(P_NS, "bg"))
    m_bg_pr = ET.SubElement(m_bg, _qn(P_NS, "bgPr"))
    m_bg_sf = ET.SubElement(m_bg_pr, _qn(A_NS, "solidFill"))
    ET.SubElement(m_bg_sf, _qn(A_NS, "srgbClr"), {"val": "FFFFFF"})
    ET.SubElement(m_bg_pr, _qn(A_NS, "effectLst"))
    m_tree = ET.SubElement(m_csld, _qn(P_NS, "spTree"))
    for el in _make_sp_tree_header():
        m_tree.append(el)
    # Subtle top accent bar on master
    m_tree.append(
        _make_placeholder_sp(
            10,
            "AccentBar",
            "",
            None,
            (0, 0, cx, 72000),
            [{"text": "", "level": 0}],
            fill_hex="1B365D",
        )
    )
    ET.SubElement(
        master_root,
        _qn(P_NS, "clrMap"),
        {
            "bg1": "lt1",
            "tx1": "dk1",
            "bg2": "lt2",
            "tx2": "dk2",
            "accent1": "accent1",
            "accent2": "accent2",
            "accent3": "accent3",
            "accent4": "accent4",
            "accent5": "accent5",
            "accent6": "accent6",
            "hlink": "hlink",
            "folHlink": "folHlink",
        },
    )
    sld_layout_id_lst = ET.SubElement(master_root, _qn(P_NS, "sldLayoutIdLst"))
    for lid, r_id in ((2147483649, "rId1"), (2147483650, "rId2"), (2147483651, "rId3"), (2147483652, "rId4")):
        ET.SubElement(sld_layout_id_lst, _qn(P_NS, "sldLayoutId"), {"id": str(lid), _qn(R_NS, "id"): r_id})

    # Theme
    theme_xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="{A_NS}" name="AcademicClean">
  <a:themeElements>
    <a:clrScheme name="AcademicClean">
      <a:dk1><a:srgbClr val="1E293B"/></a:dk1>
      <a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>
      <a:dk2><a:srgbClr val="1B365D"/></a:dk2>
      <a:lt2><a:srgbClr val="F8FAFC"/></a:lt2>
      <a:accent1><a:srgbClr val="0F766E"/></a:accent1>
      <a:accent2><a:srgbClr val="2563EB"/></a:accent2>
      <a:accent3><a:srgbClr val="B45309"/></a:accent3>
      <a:accent4><a:srgbClr val="475569"/></a:accent4>
      <a:accent5><a:srgbClr val="0369A1"/></a:accent5>
      <a:accent6><a:srgbClr val="64748B"/></a:accent6>
      <a:hlink><a:srgbClr val="2563EB"/></a:hlink>
      <a:folHlink><a:srgbClr val="7C3AED"/></a:folHlink>
    </a:clrScheme>
    <a:fontScheme name="AcademicClean">
      <a:majorFont><a:latin typeface="Arial"/><a:ea typeface="Noto Sans CJK SC"/><a:cs typeface="Arial"/></a:majorFont>
      <a:minorFont><a:latin typeface="Arial"/><a:ea typeface="Noto Sans CJK SC"/><a:cs typeface="Arial"/></a:minorFont>
    </a:fontScheme>
    <a:fmtScheme name="AcademicClean">
      <a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>
      <a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="25400"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="38100"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>
      <a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>
      <a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>
    </a:fmtScheme>
  </a:themeElements>
</a:theme>'''.encode("utf-8")

    # Layouts
    layout1 = build_layout(
        "Title Slide",
        "title",
        [
            (2, "Title 1", "ctrTitle", None, (914400, 1828800, 10363200, 1463040), 34.0, True, "1B365D"),
            (3, "Subtitle 2", "subTitle", "1", (914400, 3474720, 10363200, 1371600), 18.0, False, "475569"),
            (4, "Footer", "ftr", "10", (640080, 6355080, 8229600, 365760), 10.0, False, "64748B"),
            (5, "Slide Number", "sldNum", "12", (10515600, 6355080, 1097280, 365760), 10.0, False, "64748B"),
        ],
    )
    layout2 = build_layout(
        "Title and Content",
        "obj",
        [
            (2, "Title 1", "title", None, (640080, 320040, 10911840, 822960), 24.0, True, "1B365D"),
            (3, "Content Placeholder 2", "body", "1", (640080, 1280160, 10911840, 4846320), 16.0, False, "1E293B"),
            (4, "Footer", "ftr", "10", (640080, 6355080, 8229600, 365760), 10.0, False, "64748B"),
            (5, "Slide Number", "sldNum", "12", (10515600, 6355080, 1097280, 365760), 10.0, False, "64748B"),
        ],
    )
    layout3 = build_layout(
        "Two Content",
        "twoObj",
        [
            (2, "Title 1", "title", None, (640080, 320040, 10911840, 822960), 24.0, True, "1B365D"),
            (3, "Left Content", "body", "1", (640080, 1280160, 5212080, 4846320), 15.0, False, "1E293B"),
            (4, "Right Content", "body", "2", (6339840, 1280160, 5212080, 4846320), 15.0, False, "1E293B"),
            (5, "Footer", "ftr", "10", (640080, 6355080, 8229600, 365760), 10.0, False, "64748B"),
            (6, "Slide Number", "sldNum", "12", (10515600, 6355080, 1097280, 365760), 10.0, False, "64748B"),
        ],
    )
    layout4 = build_layout(
        "Blank",
        "blank",
        [
            (4, "Footer", "ftr", "10", (640080, 6355080, 8229600, 365760), 10.0, False, "64748B"),
            (5, "Slide Number", "sldNum", "12", (10515600, 6355080, 1097280, 365760), 10.0, False, "64748B"),
        ],
    )

    pres_xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:p="{P_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}">
  <p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>
  <p:notesMasterIdLst><p:notesMasterId r:id="rId3"/></p:notesMasterIdLst>
  <p:sldIdLst/>
  <p:sldSz cx="{cx}" cy="{cy}" type="screen16x9"/>
  <p:notesSz cx="6858000" cy="9144000"/>
</p:presentation>'''.encode("utf-8")

    pres_rels = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{REL_NS}">
  <Relationship Id="rId1" Type="{MASTER_REL_TYPE}" Target="slideMasters/slideMaster1.xml"/>
  <Relationship Id="rId2" Type="{THEME_REL_TYPE}" Target="theme/theme1.xml"/>
  <Relationship Id="rId3" Type="{NOTES_MASTER_REL_TYPE}" Target="notesMasters/notesMaster1.xml"/>
</Relationships>'''.encode("utf-8")

    master_rels = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{REL_NS}">
  <Relationship Id="rId1" Type="{LAYOUT_REL_TYPE}" Target="../slideLayouts/slideLayout1.xml"/>
  <Relationship Id="rId2" Type="{LAYOUT_REL_TYPE}" Target="../slideLayouts/slideLayout2.xml"/>
  <Relationship Id="rId3" Type="{LAYOUT_REL_TYPE}" Target="../slideLayouts/slideLayout3.xml"/>
  <Relationship Id="rId4" Type="{LAYOUT_REL_TYPE}" Target="../slideLayouts/slideLayout4.xml"/>
  <Relationship Id="rId5" Type="{THEME_REL_TYPE}" Target="../theme/theme1.xml"/>
</Relationships>'''.encode("utf-8")

    layout_rels = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{REL_NS}">
  <Relationship Id="rId1" Type="{MASTER_REL_TYPE}" Target="../slideMasters/slideMaster1.xml"/>
</Relationships>'''.encode("utf-8")

    notes_master_xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:notesMaster xmlns:p="{P_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}">
  <p:cSld><p:spTree>
    <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
    <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>
  </p:spTree></p:cSld>
  <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>
</p:notesMaster>'''.encode("utf-8")

    notes_master_rels = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{REL_NS}">
  <Relationship Id="rId1" Type="{THEME_REL_TYPE}" Target="../theme/theme1.xml"/>
</Relationships>'''.encode("utf-8")

    root_rels = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{REL_NS}">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>
</Relationships>'''.encode("utf-8")

    ct_xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="{CT_NS}">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Default Extension="png" ContentType="image/png"/>
  <Default Extension="jpg" ContentType="image/jpeg"/>
  <Default Extension="jpeg" ContentType="image/jpeg"/>
  <Default Extension="svg" ContentType="image/svg+xml"/>
  <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
  <Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>
  <Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>
  <Override PartName="/ppt/slideLayouts/slideLayout2.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>
  <Override PartName="/ppt/slideLayouts/slideLayout3.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>
  <Override PartName="/ppt/slideLayouts/slideLayout4.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>
  <Override PartName="/ppt/notesMasters/notesMaster1.xml" ContentType="{NOTES_MASTER_CT}"/>
  <Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>
</Types>'''.encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct_xml)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("ppt/presentation.xml", pres_xml)
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels)
        zf.writestr("ppt/theme/theme1.xml", theme_xml)
        zf.writestr("ppt/slideMasters/slideMaster1.xml", _serialize_xml(master_root))
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", master_rels)
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", layout1)
        zf.writestr("ppt/slideLayouts/slideLayout2.xml", layout2)
        zf.writestr("ppt/slideLayouts/slideLayout3.xml", layout3)
        zf.writestr("ppt/slideLayouts/slideLayout4.xml", layout4)
        for i in range(1, 5):
            zf.writestr(f"ppt/slideLayouts/_rels/slideLayout{i}.xml.rels", layout_rels)
        zf.writestr("ppt/notesMasters/notesMaster1.xml", notes_master_xml)
        zf.writestr("ppt/notesMasters/_rels/notesMaster1.xml.rels", notes_master_rels)
    return buf.getvalue()


def _ensure_content_type(entries: Dict[str, bytes], ext_or_part: str, content_type: str, is_override: bool = True) -> None:
    _register_xml_namespaces(entries["[Content_Types].xml"], default_ns=CT_NS)
    ct_root = ET.fromstring(entries["[Content_Types].xml"])
    if is_override:
        part_name = "/" + ext_or_part.lstrip("/")
        for ch in ct_root:
            if ch.tag.endswith("Override") and ch.attrib.get("PartName") == part_name:
                ch.attrib["ContentType"] = content_type
                entries["[Content_Types].xml"] = _serialize_xml(ct_root, default_ns=CT_NS)
                return
        ET.SubElement(ct_root, _qn(CT_NS, "Override"), {"PartName": part_name, "ContentType": content_type})
    else:
        ext = ext_or_part.lstrip(".").lower()
        for ch in ct_root:
            if ch.tag.endswith("Default") and ch.attrib.get("Extension", "").lower() == ext:
                entries["[Content_Types].xml"] = _serialize_xml(ct_root, default_ns=CT_NS)
                return
        ET.SubElement(ct_root, _qn(CT_NS, "Default"), {"Extension": ext, "ContentType": content_type})
    entries["[Content_Types].xml"] = _serialize_xml(ct_root, default_ns=CT_NS)


def _remove_content_type_override(entries: Dict[str, bytes], part: str) -> None:
    _register_xml_namespaces(entries["[Content_Types].xml"], default_ns=CT_NS)
    ct_root = ET.fromstring(entries["[Content_Types].xml"])
    part_name = "/" + part.lstrip("/")
    for ch in list(ct_root):
        if ch.tag.endswith("Override") and ch.attrib.get("PartName") == part_name:
            ct_root.remove(ch)
    entries["[Content_Types].xml"] = _serialize_xml(ct_root, default_ns=CT_NS)


def _next_numbered_part(entries: Dict[str, bytes], prefix: str, suffix: str = ".xml") -> str:
    n = 1
    while f"{prefix}{n}{suffix}" in entries:
        n += 1
    return f"{prefix}{n}{suffix}"


def _add_rel(entries: Dict[str, bytes], part: str, rel_type: str, target_part: str) -> str:
    rp = _rels_path_for(part)
    if rp in entries:
        _register_xml_namespaces(entries[rp], default_ns=REL_NS)
        root = ET.fromstring(entries[rp])
    else:
        root = ET.Element(_qn(REL_NS, "Relationships"))
    used = {ch.attrib.get("Id", "") for ch in root}
    n = 1
    while f"rId{n}" in used:
        n += 1
    rid = f"rId{n}"
    ET.SubElement(
        root,
        _qn(REL_NS, "Relationship"),
        {"Id": rid, "Type": rel_type, "Target": _relative_target(part, target_part)},
    )
    entries[rp] = _serialize_xml(root, default_ns=REL_NS)
    return rid


def _add_media_to_slide(entries: Dict[str, bytes], slide_part: str, img_path: Path) -> Tuple[str, Optional[Tuple[int, int]]]:
    data = img_path.read_bytes()
    ext = img_path.suffix.lower() or ".png"
    ct_map = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".svg": "image/svg+xml"}
    if ext in ct_map:
        _ensure_content_type(entries, ext, ct_map[ext], is_override=False)
    media_part = _next_numbered_part(entries, "ppt/media/image", ext)
    entries[media_part] = data
    rid = _add_rel(entries, slide_part, IMAGE_REL_TYPE, media_part)
    return rid, read_image_size(data, ext)


def _fit_bbox_aspect(box: Tuple[int, int, int, int], px_size: Optional[Tuple[int, int]]) -> Tuple[int, int, int, int]:
    x, y, cx, cy = box
    if not px_size or px_size[0] <= 0 or px_size[1] <= 0 or cx <= 0 or cy <= 0:
        return box
    img_ar = px_size[0] / px_size[1]
    box_ar = cx / cy
    if img_ar >= box_ar:
        new_cx = cx
        new_cy = max(1, int(round(cx / img_ar)))
        new_x = x
        new_y = y + (cy - new_cy) // 2
    else:
        new_cy = cy
        new_cx = max(1, int(round(cy * img_ar)))
        new_y = y
        new_x = x + (cx - new_cx) // 2
    return (new_x, new_y, new_cx, new_cy)


def _bbox_in_to_emu(bbox_in: List[float]) -> Tuple[int, int, int, int]:
    return (
        int(round(float(bbox_in[0]) * EMU_PER_INCH)),
        int(round(float(bbox_in[1]) * EMU_PER_INCH)),
        int(round(float(bbox_in[2]) * EMU_PER_INCH)),
        int(round(float(bbox_in[3]) * EMU_PER_INCH)),
    )


def _normalize_paragraphs(items: Any, bullet: bool = True) -> List[Dict[str, Any]]:
    if items is None:
        return []
    if isinstance(items, str):
        lines = [ln.strip() for ln in items.splitlines() if ln.strip()]
        return [{"text": ln, "level": 0, "bullet": bullet} for ln in lines]
    if isinstance(items, list):
        out: List[Dict[str, Any]] = []
        for it in items:
            if isinstance(it, dict):
                d = dict(it)
                d.setdefault("level", 0)
                d.setdefault("bullet", bullet)
                out.append(d)
            else:
                out.append({"text": str(it), "level": 0, "bullet": bullet})
        return out
    return [{"text": str(items), "level": 0, "bullet": bullet}]


def _set_shape_paragraphs(sp: ET.Element, paragraphs: List[Dict[str, Any]], theme_font: str = "Arial", default_size_pt: Optional[float] = None, default_color: Optional[str] = None) -> None:
    tx_body = sp.find(_qn(P_NS, "txBody"))
    if tx_body is None:
        tx_body = ET.SubElement(sp, _qn(P_NS, "txBody"))
    # Capture original styling from first run/para if present
    orig_sz = None
    orig_color = None
    orig_font = None
    orig_bold = False
    orig_p = tx_body.find(_qn(A_NS, "p"))
    if orig_p is not None:
        orig_r = orig_p.find(_qn(A_NS, "r"))
        if orig_r is not None:
            r_pr = orig_r.find(_qn(A_NS, "rPr"))
            if r_pr is not None:
                if "sz" in r_pr.attrib:
                    try:
                        orig_sz = int(r_pr.attrib["sz"]) / 100.0
                    except ValueError:
                        pass
                orig_bold = r_pr.attrib.get("b") == "1"
                latin = r_pr.find(_qn(A_NS, "latin"))
                if latin is not None and latin.attrib.get("typeface"):
                    orig_font = latin.attrib["typeface"]
                srgb = r_pr.find(f".//{_qn(A_NS, 'srgbClr')}")
                if srgb is not None and "val" in srgb.attrib:
                    orig_color = srgb.attrib["val"]

    body_pr = tx_body.find(_qn(A_NS, "bodyPr"))
    lst_style = tx_body.find(_qn(A_NS, "lstStyle"))
    for ch in list(tx_body):
        if ch.tag == _qn(A_NS, "p"):
            tx_body.remove(ch)
    if body_pr is None:
        tx_body.insert(0, ET.Element(_qn(A_NS, "bodyPr"), {"wrap": "square"}))
    if lst_style is None:
        tx_body.insert(1, ET.Element(_qn(A_NS, "lstStyle")))

    sz_use = default_size_pt or orig_sz or 16.0
    clr_use = (default_color or orig_color or "1E293B").lstrip("#").upper()
    font_use = orig_font or theme_font

    if not paragraphs:
        paragraphs = [{"text": "", "level": 0}]
    for item in paragraphs:
        p = ET.SubElement(tx_body, _qn(A_NS, "p"))
        lvl = int(item.get("level", 0))
        p_attr: Dict[str, str] = {}
        if lvl > 0:
            p_attr["lvl"] = str(lvl)
        if item.get("align"):
            p_attr["algn"] = str(item["align"])
        p_pr = ET.SubElement(p, _qn(A_NS, "pPr"), p_attr)
        if item.get("bullet"):
            ET.SubElement(p_pr, _qn(A_NS, "buChar"), {"char": "•"})
        else:
            ET.SubElement(p_pr, _qn(A_NS, "buNone"))
        r = ET.SubElement(p, _qn(A_NS, "r"))
        sz_i = float(item.get("font_size_pt", sz_use))
        bold_i = bool(item.get("bold", orig_bold))
        clr_i = str(item.get("color_hex", clr_use)).lstrip("#").upper()
        r_pr = ET.SubElement(
            r,
            _qn(A_NS, "rPr"),
            {"lang": "en-US", "sz": str(int(round(sz_i * 100))), "b": "1" if bold_i else "0", "dirty": "0"},
        )
        sf = ET.SubElement(r_pr, _qn(A_NS, "solidFill"))
        ET.SubElement(sf, _qn(A_NS, "srgbClr"), {"val": clr_i})
        ET.SubElement(r_pr, _qn(A_NS, "latin"), {"typeface": font_use})
        ET.SubElement(r_pr, _qn(A_NS, "ea"), {"typeface": font_use})
        t_el = ET.SubElement(r, _qn(A_NS, "t"))
        t_el.text = str(item.get("text", ""))
        ET.SubElement(p, _qn(A_NS, "endParaRPr"), {"lang": "en-US", "sz": str(int(round(sz_i * 100)))})


def _set_slide_notes(entries: Dict[str, bytes], slide_part: str, notes_text: str) -> str:
    s_rels = _parse_rels(entries, slide_part)
    notes_part = next((r["resolved"] for r in s_rels if r["type"] == NOTES_REL_TYPE), "")
    if not notes_part or notes_part not in entries:
        notes_part = _next_numbered_part(entries, "ppt/notesSlides/notesSlide")
        _ensure_content_type(entries, notes_part, NOTES_CT, is_override=True)
        _add_rel(entries, slide_part, NOTES_REL_TYPE, notes_part)
        # Ensure notesMaster exists
        pres_rels = _parse_rels(entries, "ppt/presentation.xml")
        nm_part = next((r["resolved"] for r in pres_rels if r["type"] == NOTES_MASTER_REL_TYPE), "")
        if not nm_part or nm_part not in entries:
            nm_part = "ppt/notesMasters/notesMaster1.xml"
            if nm_part not in entries:
                entries[nm_part] = (
                    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    f'<p:notesMaster xmlns:p="{P_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}">'
                    f'<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                    f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
                    f'</p:spTree></p:cSld>'
                    f'<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
                    f'</p:notesMaster>'
                ).encode("utf-8")
                _ensure_content_type(entries, nm_part, NOTES_MASTER_CT, is_override=True)
                _add_rel(entries, "ppt/presentation.xml", NOTES_MASTER_REL_TYPE, nm_part)
        _add_rel(entries, notes_part, SLIDE_REL_TYPE, slide_part)
        _add_rel(entries, notes_part, NOTES_MASTER_REL_TYPE, nm_part)

        n_root = ET.Element(_qn(P_NS, "notes"))
        c_sld = ET.SubElement(n_root, _qn(P_NS, "cSld"))
        sp_tree = ET.SubElement(c_sld, _qn(P_NS, "spTree"))
        for el in _make_sp_tree_header():
            sp_tree.append(el)
        sp_tree.append(
            _make_placeholder_sp(
                2,
                "Notes Placeholder 1",
                "body",
                "1",
                (685800, 4343400, 5486400, 4114800),
                _normalize_paragraphs(notes_text, bullet=False),
                default_size_pt=12.0,
                default_color="000000",
            )
        )
        entries[notes_part] = _serialize_xml(n_root)
        return notes_part

    _register_xml_namespaces(entries[notes_part])
    n_root = ET.fromstring(entries[notes_part])
    body_sp = None
    for sp in n_root.findall(f".//{_qn(P_NS, 'sp')}"):
        nv = sp.find(_qn(P_NS, "nvSpPr"))
        nv_pr = nv.find(_qn(P_NS, "nvPr")) if nv is not None else None
        ph = nv_pr.find(_qn(P_NS, "ph")) if nv_pr is not None else None
        if ph is not None and ph.attrib.get("type") == "body":
            body_sp = sp
            break
    if body_sp is None:
        sp_tree = n_root.find(f".//{_qn(P_NS, 'spTree')}")
        if sp_tree is not None:
            sp_tree.append(
                _make_placeholder_sp(
                    3,
                    "Notes Placeholder",
                    "body",
                    "1",
                    (685800, 4343400, 5486400, 4114800),
                    _normalize_paragraphs(notes_text, bullet=False),
                    default_size_pt=12.0,
                    default_color="000000",
                )
            )
    else:
        _set_shape_paragraphs(body_sp, _normalize_paragraphs(notes_text, bullet=False), default_size_pt=12.0, default_color="000000")
    entries[notes_part] = _serialize_xml(n_root)
    return notes_part


def _choose_layout(layouts: List[Dict[str, Any]], hint: str) -> Dict[str, Any]:
    if not layouts:
        raise ValueError("No slideLayouts found in PPTX template")
    h = (hint or "").strip().lower()
    if h:
        for l in layouts:
            if l["name"].lower() == h or l.get("type", "").lower() == h:
                return l
        alias_map = {
            "title": ("title", "ctrtitle", "title slide"),
            "title_slide": ("title", "title slide"),
            "title_and_content": ("obj", "title and content", "tx"),
            "content": ("obj", "title and content", "tx"),
            "two_content": ("twoobj", "two content", "twotx", "comparison"),
            "two_column": ("twoobj", "two content", "twotx"),
            "blank": ("blank",),
        }
        targets = alias_map.get(h, (h,))
        for t in targets:
            for l in layouts:
                if t in l["name"].lower() or t == l.get("type", "").lower():
                    return l
    # Fallback: prefer Title and Content / obj
    for l in layouts:
        if l.get("type") in ("obj", "tx") or "content" in l["name"].lower():
            return l
    return layouts[0]


def _next_shape_id(sp_tree: ET.Element) -> int:
    max_id = 1
    for c_nv in sp_tree.findall(f".//{_qn(P_NS, 'cNvPr')}"):
        try:
            max_id = max(max_id, int(c_nv.attrib.get("id", "1")))
        except ValueError:
            pass
    return max_id + 1


def _build_slide_from_spec(
    entries: Dict[str, bytes],
    slide_spec: Dict[str, Any],
    slide_num_display: int,
    layouts: List[Dict[str, Any]],
    slide_size_emu: Tuple[int, int],
    theme: Dict[str, Any],
    base_dir: Optional[Path] = None,
) -> Tuple[str, List[str]]:
    warnings: List[str] = []
    layout_meta = _choose_layout(layouts, str(slide_spec.get("layout", "title_and_content")))
    slide_part = _next_numbered_part(entries, "ppt/slides/slide")
    _ensure_content_type(entries, slide_part, SLIDE_CT, is_override=True)
    _add_rel(entries, "ppt/presentation.xml", SLIDE_REL_TYPE, slide_part)
    _add_rel(entries, slide_part, LAYOUT_REL_TYPE, layout_meta["part"])

    s_root = ET.Element(_qn(P_NS, "sld"))
    c_sld = ET.SubElement(s_root, _qn(P_NS, "cSld"))
    sp_tree = ET.SubElement(c_sld, _qn(P_NS, "spTree"))
    for el in _make_sp_tree_header():
        sp_tree.append(el)

    theme_colors = theme.get("colors", {})
    major_font = theme.get("major_font", "Arial")
    minor_font = theme.get("minor_font", "Arial")
    title_clr = theme_colors.get("dk2", theme_colors.get("tx1", "1B365D"))
    body_clr = theme_colors.get("tx1", "1E293B")
    muted_clr = theme_colors.get("accent4", "64748B")
    accent_clr = theme_colors.get("accent1", "0F766E")

    sw, sh = slide_size_emu
    sid = 2
    phs = layout_meta.get("placeholders", [])

    def find_ph(types: Tuple[str, ...], idx_pref: Optional[str] = None) -> Optional[Dict[str, Any]]:
        if idx_pref is not None:
            for p in phs:
                if p.get("type") in types and str(p.get("idx")) == idx_pref:
                    return p
        for p in phs:
            if p.get("type") in types:
                return p
        return None

    # Title
    title_text = str(slide_spec.get("title", "") or "")
    if title_text:
        t_ph = find_ph(("title", "ctrTitle"))
        t_bbox = tuple(t_ph["bbox_emu"]) if t_ph and t_ph.get("bbox_emu") else (int(sw * 0.052), int(sh * 0.045), int(sw * 0.895), int(sh * 0.12))
        is_ctr = (t_ph and t_ph.get("type") == "ctrTitle") or str(slide_spec.get("layout", "")).lower() in ("title", "title_slide")
        t_fsz = 32.0 if is_ctr else 22.0
        sp_tree.append(
            _make_placeholder_sp(
                sid,
                t_ph["name"] if t_ph else "Title",
                t_ph["type"] if t_ph else "title",
                t_ph["idx"] if t_ph else None,
                t_bbox,  # type: ignore
                [{"text": title_text, "level": 0, "bullet": False, "font_size_pt": t_fsz, "bold": True, "color_hex": title_clr}],
                font_name=major_font,
                default_size_pt=t_fsz,
                default_color=title_clr,
                bold_default=True,
            )
        )
        sid += 1

    # Subtitle (title slide)
    subtitle_text = str(slide_spec.get("subtitle", "") or "")
    if subtitle_text:
        s_ph = find_ph(("subTitle", "body"))
        s_bbox = tuple(s_ph["bbox_emu"]) if s_ph and s_ph.get("bbox_emu") else (int(sw * 0.075), int(sh * 0.50), int(sw * 0.85), int(sh * 0.22))
        sp_tree.append(
            _make_placeholder_sp(
                sid,
                s_ph["name"] if s_ph else "Subtitle",
                s_ph["type"] if s_ph else "subTitle",
                s_ph["idx"] if s_ph else "1",
                s_bbox,  # type: ignore
                _normalize_paragraphs(subtitle_text, bullet=False),
                font_name=minor_font,
                default_size_pt=16.0,
                default_color=muted_clr,
            )
        )
        sid += 1

    # Determine content boxes for body, left/right columns, images, tables
    body_phs = [p for p in phs if p.get("type") in ("body", "obj")]
    images = list(slide_spec.get("images") or [])
    tables = list(slide_spec.get("tables") or [])
    bullets = slide_spec.get("bullets") or slide_spec.get("body")
    left_bullets = slide_spec.get("left_bullets")
    right_bullets = slide_spec.get("right_bullets")

    content_top = int(sh * 0.185)
    content_h = int(sh * 0.705)
    margin_x = int(sw * 0.052)
    full_w = sw - 2 * margin_x

    has_right_visual = bool(images or tables or right_bullets)
    if left_bullets is not None or right_bullets is not None:
        left_box = tuple(body_phs[0]["bbox_emu"]) if len(body_phs) >= 1 and body_phs[0].get("bbox_emu") else (margin_x, content_top, int(full_w * 0.48), content_h)
        right_box = tuple(body_phs[1]["bbox_emu"]) if len(body_phs) >= 2 and body_phs[1].get("bbox_emu") else (margin_x + int(full_w * 0.52), content_top, int(full_w * 0.48), content_h)
        if left_bullets:
            sp_tree.append(
                _make_placeholder_sp(
                    sid,
                    "Left Content",
                    "body",
                    "1",
                    left_box,  # type: ignore
                    _normalize_paragraphs(left_bullets, bullet=True),
                    font_name=minor_font,
                    default_size_pt=14.5,
                    default_color=body_clr,
                )
            )
            sid += 1
        if right_bullets:
            sp_tree.append(
                _make_placeholder_sp(
                    sid,
                    "Right Content",
                    "body",
                    "2",
                    right_box,  # type: ignore
                    _normalize_paragraphs(right_bullets, bullet=True),
                    font_name=minor_font,
                    default_size_pt=14.5,
                    default_color=body_clr,
                )
            )
            sid += 1
    elif bullets:
        if has_right_visual:
            b_box = (margin_x, content_top, int(full_w * 0.46), content_h)
        elif body_phs and body_phs[0].get("bbox_emu"):
            b_box = tuple(body_phs[0]["bbox_emu"])  # type: ignore
        else:
            b_box = (margin_x, content_top, full_w, content_h)
        sp_tree.append(
            _make_placeholder_sp(
                sid,
                "Body Content",
                "body",
                "1",
                b_box,
                _normalize_paragraphs(bullets, bullet=True),
                font_name=minor_font,
                default_size_pt=15.0,
                default_color=body_clr,
            )
        )
        sid += 1

    # Place images
    if images:
        default_img_box = (
            (margin_x + int(full_w * 0.49), content_top, int(full_w * 0.51), int(content_h * 0.88))
            if (bullets or left_bullets)
            else (margin_x + int(full_w * 0.08), content_top, int(full_w * 0.84), int(content_h * 0.86))
        )
        for idx_im, im in enumerate(images):
            raw_p = Path(str(im.get("path", "")))
            if not raw_p.is_absolute() and base_dir is not None:
                cand = base_dir / raw_p
                if cand.exists():
                    raw_p = cand
            if not raw_p.exists():
                warnings.append(f"Slide {slide_num_display}: missing image file {im.get('path')}")
                continue
            r_id, px_size = _add_media_to_slide(entries, slide_part, raw_p)
            box = _bbox_in_to_emu(im["bbox_in"]) if im.get("bbox_in") else default_img_box
            if len(images) > 1 and not im.get("bbox_in"):
                slot_h = max(1, default_img_box[3] // len(images) - 91440)
                box = (default_img_box[0], default_img_box[1] + idx_im * (slot_h + 91440), default_img_box[2], slot_h)
            fitted = _fit_bbox_aspect(box, px_size)
            sp_tree.append(_make_pic_elem(sid, f"Picture {sid}", r_id, fitted))
            sid += 1
            cap = str(im.get("caption", "") or "").strip()
            if cap:
                cap_box = (box[0], min(sh - int(sh * 0.12), fitted[1] + fitted[3] + 45720), box[2], int(sh * 0.07))
                sp_tree.append(
                    _make_placeholder_sp(
                        sid,
                        f"Caption {sid}",
                        "",
                        None,
                        cap_box,
                        [{"text": cap, "level": 0, "bullet": False, "font_size_pt": 11.0, "color_hex": muted_clr}],
                        font_name=minor_font,
                        default_size_pt=11.0,
                        default_color=muted_clr,
                    )
                )
                sid += 1

    # Place tables
    if tables:
        default_tbl_box = (
            (margin_x + int(full_w * 0.49), content_top, int(full_w * 0.51), int(content_h * 0.85))
            if (bullets or left_bullets)
            else (margin_x, content_top, full_w, int(content_h * 0.82))
        )
        for tb in tables:
            box = _bbox_in_to_emu(tb["bbox_in"]) if tb.get("bbox_in") else default_tbl_box
            sp_tree.append(
                _make_table_elem(
                    sid,
                    f"Table {sid}",
                    [str(h) for h in (tb.get("headers") or [])],
                    [[str(c) for c in r] for r in (tb.get("rows") or [])],
                    box,
                    font_name=minor_font,
                    header_bg=title_clr,
                    body_bg=theme_colors.get("lt2", "F8FAFC"),
                )
            )
            sid += 1
            cap = str(tb.get("caption", "") or "").strip()
            if cap:
                cap_box = (box[0], min(sh - int(sh * 0.11), box[1] + box[3] + 45720), box[2], int(sh * 0.06))
                sp_tree.append(
                    _make_placeholder_sp(
                        sid,
                        f"Table Caption {sid}",
                        "",
                        None,
                        cap_box,
                        [{"text": cap, "level": 0, "bullet": False, "font_size_pt": 11.0, "color_hex": muted_clr}],
                        font_name=minor_font,
                        default_size_pt=11.0,
                        default_color=muted_clr,
                    )
                )
                sid += 1

    # Footer and slide number
    footer_text = str(slide_spec.get("footer", "") or "").strip()
    if footer_text:
        f_ph = find_ph(("ftr",))
        f_box = tuple(f_ph["bbox_emu"]) if f_ph and f_ph.get("bbox_emu") else (margin_x, int(sh * 0.925), int(sw * 0.65), int(sh * 0.05))
        sp_tree.append(
            _make_placeholder_sp(
                sid,
                "Footer",
                "ftr",
                f_ph["idx"] if f_ph else "10",
                f_box,  # type: ignore
                [{"text": footer_text, "level": 0, "bullet": False, "font_size_pt": 10.0, "color_hex": muted_clr}],
                font_name=minor_font,
                default_size_pt=10.0,
                default_color=muted_clr,
            )
        )
        sid += 1

    n_ph = find_ph(("sldNum",))
    n_box = tuple(n_ph["bbox_emu"]) if n_ph and n_ph.get("bbox_emu") else (int(sw * 0.86), int(sh * 0.925), int(sw * 0.09), int(sh * 0.05))
    sp_tree.append(
        _make_placeholder_sp(
            sid,
            "Slide Number",
            "sldNum",
            n_ph["idx"] if n_ph else "12",
            n_box,  # type: ignore
            [{"text": str(slide_num_display), "level": 0, "bullet": False, "font_size_pt": 10.0, "color_hex": muted_clr, "align": "r"}],
            font_name=minor_font,
            default_size_pt=10.0,
            default_color=muted_clr,
            align="r",
        )
    )

    clr_map = ET.SubElement(s_root, _qn(P_NS, "clrMapOvr"))
    ET.SubElement(clr_map, _qn(A_NS, "masterClrMapping"))
    entries[slide_part] = _serialize_xml(s_root)

    notes_text = str(slide_spec.get("notes", "") or "").strip()
    if notes_text:
        _set_slide_notes(entries, slide_part, notes_text)

    # Register in presentation.xml sldIdLst
    _register_xml_namespaces(entries["ppt/presentation.xml"])
    pres_root = ET.fromstring(entries["ppt/presentation.xml"])
    sld_id_lst = pres_root.find(_qn(P_NS, "sldIdLst"))
    if sld_id_lst is None:
        sld_id_lst = ET.SubElement(pres_root, _qn(P_NS, "sldIdLst"))
    existing_ids = {int(el.attrib.get("id", "255")) for el in sld_id_lst if el.attrib.get("id", "").isdigit()}
    next_id = max(existing_ids | {255}) + 1
    pres_rels = _parse_rels(entries, "ppt/presentation.xml")
    slide_rid = next(r["id"] for r in pres_rels if r["resolved"] == slide_part)
    ET.SubElement(sld_id_lst, _qn(P_NS, "sldId"), {"id": str(next_id), _qn(R_NS, "id"): slide_rid})
    entries["ppt/presentation.xml"] = _serialize_xml(pres_root)
    return slide_part, warnings


def _apply_surgical_slide_edit(
    entries: Dict[str, bytes],
    slide_meta: Dict[str, Any],
    op: Dict[str, Any],
    theme: Dict[str, Any],
    slide_size_emu: Tuple[int, int],
    base_dir: Optional[Path] = None,
) -> List[str]:
    warnings: List[str] = []
    slide_part = slide_meta["slide_part"]
    _register_xml_namespaces(entries[slide_part])
    s_root = ET.fromstring(entries[slide_part])
    sp_tree = s_root.find(f".//{_qn(P_NS, 'spTree')}")
    if sp_tree is None:
        return [f"Slide {slide_meta['slide_index']}: missing spTree"]

    minor_font = theme.get("minor_font", "Arial")
    major_font = theme.get("major_font", "Arial")

    def find_target_sp(target: Any) -> Optional[ET.Element]:
        t_str = str(target or "").strip()
        sp_list = sp_tree.findall(_qn(P_NS, "sp"))
        if t_str.startswith("idx:") and t_str[4:].isdigit():
            idx_num = int(t_str[4:])
            if 0 <= idx_num < len(sp_list):
                return sp_list[idx_num]
        for sp in sp_list:
            nv = sp.find(_qn(P_NS, "nvSpPr"))
            c_nv = nv.find(_qn(P_NS, "cNvPr")) if nv is not None else None
            nv_pr = nv.find(_qn(P_NS, "nvPr")) if nv is not None else None
            ph = nv_pr.find(_qn(P_NS, "ph")) if nv_pr is not None else None
            if c_nv is not None:
                if c_nv.attrib.get("name") == t_str or c_nv.attrib.get("id") == t_str:
                    return sp
            if ph is not None:
                if ph.attrib.get("type") == t_str or f"ph:{ph.attrib.get('type')}:{ph.attrib.get('idx', '')}" == t_str:
                    return sp
        if t_str.startswith("contains:"):
            needle = t_str[9:].lower()
            for sp in sp_list:
                tx = _extract_txbody(sp.find(_qn(P_NS, "txBody")), theme.get("colors", {}))
                if needle in tx["text"].lower():
                    return sp
        return None

    # Convenience title / bullets updates
    if "title" in op and op["title"] is not None:
        t_sp = find_target_sp("title") or find_target_sp("ctrTitle")
        if t_sp is not None:
            _set_shape_paragraphs(t_sp, [{"text": str(op["title"]), "level": 0, "bullet": False, "bold": True}], theme_font=major_font)
        else:
            warnings.append(f"Slide {slide_meta['slide_index']}: title placeholder not found for update")

    if "bullets" in op and op["bullets"] is not None:
        b_sp = find_target_sp("body") or find_target_sp("obj")
        if b_sp is not None:
            _set_shape_paragraphs(b_sp, _normalize_paragraphs(op["bullets"], bullet=True), theme_font=minor_font)
        else:
            warnings.append(f"Slide {slide_meta['slide_index']}: body placeholder not found for update")

    for su in op.get("shape_updates") or []:
        sp = find_target_sp(su.get("target"))
        if sp is None:
            warnings.append(f"Slide {slide_meta['slide_index']}: target shape {su.get('target')!r} not found")
            continue
        paras = _normalize_paragraphs(su.get("paragraphs", su.get("bullets", su.get("text"))), bullet=bool(su.get("bullet", "bullets" in su)))
        _set_shape_paragraphs(
            sp,
            paras,
            theme_font=minor_font,
            default_size_pt=su.get("font_size_pt"),
            default_color=su.get("color_hex"),
        )

    for iu in op.get("image_updates") or []:
        raw_p = Path(str(iu.get("path", "")))
        if not raw_p.is_absolute() and base_dir is not None and (base_dir / raw_p).exists():
            raw_p = base_dir / raw_p
        if not raw_p.exists():
            warnings.append(f"Slide {slide_meta['slide_index']}: missing image {iu.get('path')}")
            continue
        r_id, px_size = _add_media_to_slide(entries, slide_part, raw_p)
        target_pic = None
        tgt = str(iu.get("target", "") or "")
        if tgt:
            for pic in sp_tree.findall(_qn(P_NS, "pic")):
                nv = pic.find(_qn(P_NS, "nvPicPr"))
                c_nv = nv.find(_qn(P_NS, "cNvPr")) if nv is not None else None
                if c_nv is not None and (c_nv.attrib.get("name") == tgt or c_nv.attrib.get("id") == tgt):
                    target_pic = pic
                    break
        if target_pic is not None:
            blip = target_pic.find(f".//{_qn(A_NS, 'blip')}")
            if blip is not None:
                blip.attrib[_qn(R_NS, "embed")] = r_id
        else:
            sw, sh = slide_size_emu
            box = _bbox_in_to_emu(iu["bbox_in"]) if iu.get("bbox_in") else (int(sw * 0.52), int(sh * 0.20), int(sw * 0.42), int(sh * 0.62))
            fitted = _fit_bbox_aspect(box, px_size)
            sp_tree.append(_make_pic_elem(_next_shape_id(sp_tree), f"Picture {_next_shape_id(sp_tree)}", r_id, fitted))

    for tu in op.get("table_updates") or []:
        sw, sh = slide_size_emu
        box = _bbox_in_to_emu(tu["bbox_in"]) if tu.get("bbox_in") else (int(sw * 0.08), int(sh * 0.22), int(sw * 0.84), int(sh * 0.58))
        sp_tree.append(
            _make_table_elem(
                _next_shape_id(sp_tree),
                f"Table {_next_shape_id(sp_tree)}",
                [str(h) for h in (tu.get("headers") or [])],
                [[str(c) for c in r] for r in (tu.get("rows") or [])],
                box,
                font_name=minor_font,
            )
        )

    entries[slide_part] = _serialize_xml(s_root)

    if op.get("notes") is not None:
        _set_slide_notes(entries, slide_part, str(op["notes"]))

    return warnings


def build_or_edit_pptx(
    plan: Dict[str, Any],
    output_path: Path,
    template_path: Optional[Path] = None,
    starting_deck_path: Optional[Path] = None,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Execute generate / edit / adapt plan into output_path using pure stdlib OOXML."""
    warnings: List[str] = []
    mode = str(plan.get("mode", "auto")).lower()
    has_ops = bool(plan.get("operations"))
    if mode == "auto":
        mode = "edit" if (starting_deck_path is not None and (has_ops or not plan.get("slides"))) else "generate"

    if (mode == "edit" or (mode == "adapt" and has_ops)) and starting_deck_path is not None and starting_deck_path.exists():
        src_bytes = starting_deck_path.read_bytes()
        base_info = inspect_pptx(starting_deck_path)
        is_edit_deck = True
    elif template_path is not None and template_path.exists():
        src_bytes = template_path.read_bytes()
        base_info = inspect_pptx(template_path)
        is_edit_deck = False
    else:
        src_bytes = create_builtin_template_bytes()
        base_info = inspect_pptx_bytes(src_bytes)
        is_edit_deck = False

    with zipfile.ZipFile(io.BytesIO(src_bytes), "r") as zf:
        entries: Dict[str, bytes] = {n: zf.read(n) for n in zf.namelist()}

    slide_size_emu = (base_info["slide_size_emu"]["cx"], base_info["slide_size_emu"]["cy"])
    layouts = base_info["layouts"]
    theme = base_info["theme"]

    if is_edit_deck:
        ops = list(plan.get("operations") or [])
        slides_by_idx = {s["slide_index"]: s for s in base_info["slides"]}
        preserved_slides: List[int] = []
        edited_slides: List[int] = []
        deleted_slides: List[int] = []
        added_parts: List[Tuple[Optional[int], str]] = []

        # Process operations
        for op in ops:
            act = str(op.get("action", "keep")).lower()
            sidx = op.get("slide_index")
            if act == "keep" and sidx in slides_by_idx:
                preserved_slides.append(int(sidx))
            elif act == "edit" and sidx in slides_by_idx:
                w = _apply_surgical_slide_edit(entries, slides_by_idx[int(sidx)], op, theme, slide_size_emu, base_dir=base_dir)
                warnings.extend(w)
                edited_slides.append(int(sidx))
            elif act == "delete" and sidx in slides_by_idx:
                deleted_slides.append(int(sidx))
            elif act == "add":
                s_part, w = _build_slide_from_spec(
                    entries,
                    op,
                    base_info["slide_count"] + len(added_parts) + 1,
                    layouts,
                    slide_size_emu,
                    theme,
                    base_dir=base_dir,
                )
                warnings.extend(w)
                added_parts.append((op.get("after_slide"), s_part))

        # Handle deletions / reordering in presentation.xml
        reorder = next((op.get("order") for op in ops if str(op.get("action", "")).lower() == "reorder" and op.get("order")), None)
        if deleted_slides or reorder or any(ap[0] is not None for ap in added_parts):
            _register_xml_namespaces(entries["ppt/presentation.xml"])
            pres_root = ET.fromstring(entries["ppt/presentation.xml"])
            pres_rels = _parse_rels(entries, "ppt/presentation.xml")
            rid_to_part = {r["id"]: r["resolved"] for r in pres_rels}
            part_to_rid = {r["resolved"]: r["id"] for r in pres_rels}
            sld_id_lst = pres_root.find(_qn(P_NS, "sldIdLst"))
            if sld_id_lst is not None:
                cur_elems = list(sld_id_lst)
                # Map original 1-based slide_index -> element
                orig_idx_map: Dict[int, ET.Element] = {}
                for orig_i, s_meta in enumerate(base_info["slides"], start=1):
                    for el in cur_elems:
                        if rid_to_part.get(el.attrib.get(_qn(R_NS, "id"), "")) == s_meta["slide_part"]:
                            orig_idx_map[orig_i] = el
                            break
                added_elems = {
                    part_to_rid[sp]: el
                    for _, sp in added_parts
                    for el in cur_elems
                    if el.attrib.get(_qn(R_NS, "id"), "") == part_to_rid.get(sp)
                }

                # Remove deleted
                del_parts = {slides_by_idx[d]["slide_part"] for d in deleted_slides if d in slides_by_idx}
                for dp in del_parts:
                    _remove_content_type_override(entries, dp)

                order_list = reorder if reorder else [i for i in range(1, base_info["slide_count"] + 1) if i not in deleted_slides]
                new_seq: List[ET.Element] = []
                placed_added: set = set()
                for idx_val in order_list:
                    if int(idx_val) in orig_idx_map and int(idx_val) not in deleted_slides:
                        new_seq.append(orig_idx_map[int(idx_val)])
                    for after_s, sp in added_parts:
                        if after_s is not None and int(after_s) == int(idx_val) and sp not in placed_added:
                            rid = part_to_rid.get(sp, "")
                            if rid in added_elems:
                                new_seq.append(added_elems[rid])
                                placed_added.add(sp)
                for after_s, sp in added_parts:
                    if sp not in placed_added:
                        rid = part_to_rid.get(sp, "")
                        if rid in added_elems:
                            new_seq.append(added_elems[rid])

                for el in list(sld_id_lst):
                    sld_id_lst.remove(el)
                for el in new_seq:
                    sld_id_lst.append(el)
                entries["ppt/presentation.xml"] = _serialize_xml(pres_root)
    else:
        # Generate mode onto template (or builtin)
        if template_path is not None and not plan.get("keep_template_slides", False) and base_info["slide_count"] > 0:
            _register_xml_namespaces(entries["ppt/presentation.xml"])
            pres_root = ET.fromstring(entries["ppt/presentation.xml"])
            sld_id_lst = pres_root.find(_qn(P_NS, "sldIdLst"))
            if sld_id_lst is not None:
                for el in list(sld_id_lst):
                    sld_id_lst.remove(el)
            entries["ppt/presentation.xml"] = _serialize_xml(pres_root)
            for s_meta in base_info["slides"]:
                _remove_content_type_override(entries, s_meta["slide_part"])
                entries.pop(s_meta["slide_part"], None)
                entries.pop(_rels_path_for(s_meta["slide_part"]), None)

        slides_spec = list(plan.get("slides") or [])
        for idx, s_spec in enumerate(slides_spec, start=1):
            _, w = _build_slide_from_spec(
                entries,
                s_spec,
                idx,
                layouts,
                slide_size_emu,
                theme,
                base_dir=base_dir,
            )
            warnings.extend(w)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for arcname, data in entries.items():
            zf.writestr(arcname, data)

    python_pptx_verified = None
    if HAS_PYTHON_PPTX:
        try:
            prs = _python_pptx.Presentation(str(output_path))
            python_pptx_verified = {"ok": True, "slide_count": len(prs.slides)}
        except Exception as exc:
            python_pptx_verified = {"ok": False, "error": str(exc)}
            warnings.append(f"python-pptx verification warning: {exc}")

    return {
        "output_path": str(output_path),
        "mode": mode,
        "warnings": warnings,
        "python_pptx_verified": python_pptx_verified,
        "final_inspection": inspect_pptx(output_path),
    }
