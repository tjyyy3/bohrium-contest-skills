#!/usr/bin/env python3
"""Audit one editable XRD pack and write the three v2 runtime artifacts."""
import argparse
import io
import json
import math
import re
import sys
sys.dont_write_bytecode = True
from pathlib import Path

from lxml import etree
from PIL import Image
try:
    import pymupdf as mu
except ImportError:
    import fitz as mu

from xrdskill.svg import (CARD_ID, PLAIN, SUB, colors, colored_legend, formula_indices, parse, put,
                          read_label, serialize, set_label, size, prop, lowered)
from xrdskill.layout import align
from xrdskill.appearance import check_titles, neutral_legend, restore_visibility
from xrdskill.geometry import Page
from xrdskill.spacing import font_mismatch


def validate(data):
    if not isinstance(data, dict) or not isinstance(data.get("samples"), list) or not data["samples"]:
        raise ValueError("Expected a nonempty samples array")
    if data["width_cm"] != {"single": 8.3, "double": 17.1}[data["column"]]:
        raise ValueError("column and width_cm disagree")
    for key in "ab":
        lo, hi = data["panels"][key]["x_range"]
        if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi):
            raise ValueError("Invalid x_range")
    for sample in data["samples"]:
        for record in [sample] + ([sample["card"]] if sample.get("card") is not None else []):
            x, y = record["two_theta"], record["intensity"]
            if not isinstance(record["name"], str) or not record["name"].strip():
                raise ValueError("Missing name")
            if not x or len(x) != len(y) or not all(map(math.isfinite, x + y)):
                raise ValueError("Invalid two_theta or intensity")
        if any(u > v for u, v in zip(sample["two_theta"], sample["two_theta"][1:])):
            raise ValueError("Expected ascending two_theta")
        if not all(map(math.isfinite, sample["peaks"])):
            raise ValueError("Invalid peak")


def repair(data, raw, notes=None):
    validate(data)
    root, ids = parse(raw)
    page = Page(root, ids, data["width_cm"])
    texts = {}
    for gid, group in ids.items():
        if re.fullmatch(r"panel-[ab]|[xy]label-[ab]|xtick-[ab]\d+|plabel-\d+-\d+|(?:name|legend|card)-\d+", gid):
            e = next(group.iter("{*}text"), None)
            if e is not None:
                texts[gid] = e
    if not texts:
        raise ValueError("No editable XRD labels")
    issues, changed = {}, set()

    def mark(gid, node, problem, fix):
        changed.add(node)
        item = issues.setdefault(gid, dict(element=gid, problem=[], fix=[]))
        if problem not in item["problem"]:
            item["problem"].append(problem)
        if fix not in item["fix"]:
            item["fix"].append(fix)

    def check(gid, expected, formula=False):
        if gid not in texts:
            return
        e = texts[gid]
        actual, flags = read_label(e)
        expected = " ".join(expected.split())
        plain = expected.translate(PLAIN)
        indices = formula_indices(plain) if formula else set()
        indices.update(i for i, c in enumerate(expected) if c in SUB and
                       not CARD_ID.search(expected[:i]))
        formatted = "".join(SUB[int(c)] if i in indices else c for i, c in enumerate(plain))
        problems = []
        if actual.translate(PLAIN) != plain:
            problems.append(f"文字 {actual!r} 与应有值 {plain!r} 不符")
        elif (any((i in indices) != (i in flags) for i,c in enumerate(plain) if c.isdigit())
              or ((code := CARD_ID.search(plain)) and any(i >= code.start() for i in flags))):
            problems.append(f"计量数或编号下标错误（{actual}）")
        if problems:
            set_label(e, formatted)
            mark(gid, e, problems[0], f"改为 {formatted}")

    neutral_legend(ids, texts, mark, page.notes)
    colored = colored_legend(ids, texts)
    for i, sample in enumerate(data["samples"], 1):
        for j, peak in enumerate(sample["peaks"], 1):
            check(f"plabel-{i}-{j}", f"{peak:.1f}")
        for prefix in ("name", "legend"):
            check(f"{prefix}-{i}", sample["name"], True)
        if sample.get("card"):
            check(f"card-{i}", sample["card"]["name"], True)
        colors(ids, i, mark, colored, page.notes)

    for panel in "ab":
        check("panel-" + panel, f"({panel})")
    check_titles(texts, check, page.notes)
    restore_visibility(root, ids, texts, mark)

    for gid, e in texts.items():
        for node in e.iter():
            if not isinstance(node.tag, str):
                continue
            sub = node is not e and lowered(node, e)
            if node is not e:
                if not (node.text or "").strip():
                    continue
            elif not (e.text or "").strip() and len(e) and not any((t.tail or "").strip() for t in e):
                continue
            local = size(node)
            if local is None:
                if prop(node, "font-size"):
                    page.notes.append(f"{gid}: unsupported font size, please verify")
                    continue
                local = 12.0  # Default in the reference SVG exporter.
            scale = page.font_scale(node)
            n = local * scale
            if not scale:
                page.notes.append(f"{gid}: singular font transform, please verify")
                continue
            if sub:
                if n > 8.0001:
                    target = min(8, .75*(size(e) or 7)*page.font_scale(e))
                    put(node, "font-size", f"{target/scale:.9g}px")
                    mark(gid, node, f"下标字号 {n:.5g} pt 过大", f"下标改为 {target:.4g} pt")
            elif not 5.9999 <= n <= 8.0001:
                target = min(8, max(6, n))
                put(node, "font-size", f"{target/scale:.9g}px")
                mark(gid, node, f"字号 {n:.5g} pt 超出 6–8 pt", f"字号改为 {target:g} pt")
            elif font_mismatch(node, scale):
                put(node, "font-size", f"{local:.9g}px")
                mark(gid, node, "原字体声明在导出器中超出期刊字号范围", f"明确指定等效字号 {n:g} pt")
    align(data, page, texts, mark, changed)
    if notes is not None:
        notes.extend(page.notes)
    for item in issues.values():
        for key in ("problem", "fix"):
            item[key] = "；".join(item[key])
    result = serialize(raw, root, changed)
    if (result != raw) != bool(issues) or not set(issues) <= set(ids):
        raise ValueError("SVG changes and problem list disagree")
    return result, list(issues.values())


def png_problems(src, width, aspect=None):
    try:
        with Image.open(src) as img:
            img.load()
            if img.format != "PNG":
                return ["文件不是 PNG"]
            dpi = img.info.get("dpi")
            if not dpi or min(dpi) <= 0:
                return ["PNG 缺少有效的 dpi 元数据"]
            dx, dy = dpi
            problems = []
            # PNG stores integer pixels per metre. Allow half a unit of rounding.
            if min(dpi) < 300 - .0127:
                problems.append(f"分辨率 {dx:.2f} × {dy:.2f} dpi 低于 300 dpi")
            if abs(dx-dy) > .026:
                problems.append(f"横纵分辨率不一致（{dx:.2f}、{dy:.2f} dpi）")
            if abs(img.width - width * dx / 2.54) > 1.1:
                problems.append(f"像素宽度 {img.width} 与 {width} cm 不符")
            if aspect and abs(img.height-img.width*aspect) > 1.1+aspect:
                problems.append(f"位图长宽比与 SVG 画布不符（{img.width} × {img.height}）")
            if (all(lo == hi for lo,hi in img.convert("RGB").getextrema()) or
                    ("A" in img.getbands() and img.getchannel("A").getextrema()[1] == 0)):
                problems.append("位图中无可见图稿")
            return problems
    except (OSError, ValueError, SyntaxError):
        return ["PNG 缺失或损坏"]


def render(raw, width, dpi):
    # Match the supplied exporter without injecting a duplicate XML attribute.
    root, _ = parse(raw)
    if "stroke-linejoin" not in root.attrib:
        root.set("stroke-linejoin", "round")
    if root.prefix:
        # MuPDF versions differ in their handling of prefixed SVG tags.
        clean = etree.Element(root.tag, nsmap={None: etree.QName(root).namespace})
        clean.attrib.update(root.attrib)
        clean.extend(root)
        root = clean
    with mu.open(stream=etree.tostring(root, encoding="utf-8"), filetype="svg") as doc:
        page = doc[0]
        if abs(page.rect.width * dpi / 72 - width * dpi / 2.54) <= .1:
            pix = page.get_pixmap(dpi=dpi, alpha=False)
        else:
            scale = width * dpi / (2.54 * page.rect.width)
            pix = page.get_pixmap(matrix=mu.Matrix(scale, scale), alpha=False)
        pix.set_dpi(dpi, dpi)
        payload = pix.tobytes("png")
    problems = png_problems(io.BytesIO(payload), width)
    if problems:
        raise ValueError("Invalid rendered PNG: " + str(problems))
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack_dir", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--dpi", type=int, default=600)
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--report-only", action="store_true", help="only write issues.json")
    args = parser.parse_args(argv)
    if args.dpi < 300:
        parser.error("--dpi must be >= 300")
    pack, out = args.pack_dir.resolve(), args.out_dir.resolve()
    if pack == out:
        parser.error("Use a separate output directory")
    try:
        data = json.loads((pack / "data.json").read_text(encoding="utf-8-sig"))
        notes = []
        svg, issues = repair(data, (pack / "figure.svg").read_bytes(), notes)
        if not args.quiet:
            for note in dict.fromkeys(notes):
                print("review:", note, file=sys.stderr)
        width = data["width_cm"]
        root, ids = parse(svg)
        page = Page(root, ids, width)
        problems = png_problems(pack / "figure.png", width, page.height / page.width)
        if problems:
            issues.append(dict(element="figure.png", problem="；".join(problems),
                               fix=f"按 {width} cm、{args.dpi} dpi 从修复后的 SVG 重新导出"))
        if not args.report_only:
            bitmap = render(svg, width, args.dpi)
        out.mkdir(parents=True, exist_ok=True)
        if not args.report_only:
            (out / "figure.svg").write_bytes(svg)
            (out / "figure.png").write_bytes(bitmap)
        (out / "issues.json").write_text(json.dumps(issues, ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8")
        if not args.quiet:
            print(f"issues={len(issues)}")
        return 0
    except Exception as exc:
        print(f"fix_figure: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
