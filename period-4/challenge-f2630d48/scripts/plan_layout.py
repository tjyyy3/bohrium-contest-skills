#!/usr/bin/env python3
"""plan_layout.py -- deterministic CJK / EN / bilingual label layout planner.

Reads a *layout request* (JSON) describing the target labels and the text that
the case supplies, and writes a *render plan* (JSON) that an image
generation/edit model can follow: exact glyphs, line breaks, font size, line
positions, alignment and spacing.

Design rules encoded here (see references/typesetting-rules.md):

* The text given by the case is authoritative. This script never translates,
  never abbreviates and never drops a part of a supplied string.
* The required output language decides *which* supplied parts are rendered.
  For ``zh`` only the ``zh`` part is emitted, for ``en`` only ``en``, for
  ``bilingual`` both. Parts that were not requested are recorded as dropped.
* A scientific qualifier present in the supplied text is never removed to make
  the text fit. When the text cannot fit, the plan reports ``fits: false`` and
  suggests a larger box instead of shrinking or shortening the text.

Pure Python 3.9+ standard library. No network, no third-party imports.
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata

VERSION = "1.0.0"

LANGS = ("zh", "en", "bilingual")

# --------------------------------------------------------------------------
# glyph metrics
# --------------------------------------------------------------------------

_NARROW = ".,:;!'`|"
_BRACKETS = "()[]{}"
_MATH = "+-=<>~^"
_SYMBOL = "\u00b1\u00d7\u00f7\u2248\u2264\u2265\u2260\u2192\u2190\u2191\u2193\u221d\u00b0\u00b7"


def char_em(ch: str) -> float:
    """Rough advance width of one character in em units.

    The estimate is intentionally simple and font-independent: it exists to
    decide line breaks and a safe font size, not to typeset pixels exactly.
    Over-estimating is preferred, because a too-large estimate yields extra
    whitespace while a too-small one yields overlap.
    """
    if ch == "\t":
        return 1.0
    try:
        eaw = unicodedata.east_asian_width(ch)
    except (TypeError, ValueError):
        eaw = "N"
    if eaw in ("W", "F"):
        return 1.0
    o = ord(ch)
    if 0x2070 <= o <= 0x209F:          # superscripts / subscripts
        return 0.36
    if ch.isdigit():
        return 0.56
    if ch.isupper():
        return 0.66
    if ch.islower():
        return 0.52
    if ch == " ":
        return 0.28
    if ch in _NARROW:
        return 0.26
    if ch in _BRACKETS:
        return 0.34
    if ch in _MATH:
        return 0.58
    if ch in _SYMBOL:
        return 0.62
    if ch == "\u2014":
        return 1.0
    if ch == "\u2013":
        return 0.50
    return 0.55


def text_em(text: str) -> float:
    return sum(char_em(c) for c in text)


def is_wide(ch: str) -> bool:
    try:
        return unicodedata.east_asian_width(ch) in ("W", "F")
    except (TypeError, ValueError):
        return False


def force_utf8_stdout():
    """Emit UTF-8 regardless of the console code page.

    Label text is CJK/mixed Unicode; printing it under a legacy Windows code
    page either fails or mangles it. Reconfiguring is a no-op on streams that
    cannot be reconfigured (pipes already in binary mode, older Pythons).
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, OSError):
            pass


# --------------------------------------------------------------------------
# wrapping
# --------------------------------------------------------------------------

def atomize(text: str):
    """Split text into (kind, value) atoms.

    kind is one of ``w`` (unbreakable run), ``sp`` (breakable space) or
    ``br`` (explicit line break).
    """
    out = []
    buf = ""
    for ch in text:
        if ch == "\n":
            if buf:
                out.append(("w", buf))
                buf = ""
            out.append(("br", ""))
        elif ch.isspace():
            if buf:
                out.append(("w", buf))
                buf = ""
            out.append(("sp", " "))
        elif is_wide(ch):
            if buf:
                out.append(("w", buf))
                buf = ""
            out.append(("w", ch))
        else:
            buf += ch
    if buf:
        out.append(("w", buf))
    return out


def wrap(atoms, avail_em: float):
    """Greedy wrap. Returns a list of (line_text, line_em_width)."""
    lines = []
    cur = ""
    for kind, s in atoms:
        if kind == "br":
            lines.append(cur)
            cur = ""
            continue
        if kind == "sp":
            if cur and not cur.endswith(" "):
                cur += " "
            continue
        w = text_em(s)
        if cur and text_em(cur) + w > avail_em:
            lines.append(cur)
            cur = s
        else:
            cur += s
    lines.append(cur)
    cleaned = [ln.rstrip() for ln in lines]
    if not cleaned:
        cleaned = [""]
    return [(ln, text_em(ln)) for ln in cleaned]


# --------------------------------------------------------------------------
# language part selection
# --------------------------------------------------------------------------

def select_parts(label: dict, language: str):
    """Return (rendered_text, dropped_parts, notes).

    ``label`` may carry ``text`` (already final, one language) or ``parts``
    mapping language -> supplied string. Supplied strings are used verbatim.
    """
    parts = label.get("parts")
    notes = []
    dropped = []

    if isinstance(parts, dict) and parts:
        wanted = ["zh", "en"] if language == "bilingual" else [language]
        chosen = []
        for key in wanted:
            val = parts.get(key)
            if val is None or str(val).strip() == "":
                notes.append(
                    "required language part '%s' is absent from the supplied "
                    "text; it was NOT invented" % key
                )
                continue
            chosen.append(str(val))
        for key, val in parts.items():
            if key not in wanted and val is not None and str(val).strip() != "":
                dropped.append({"part": key, "text": str(val)})
        if dropped:
            notes.append(
                "dropped unrequested language part(s): %s"
                % ", ".join(sorted(d["part"] for d in dropped))
            )
        text = "\n".join(chosen)
        if not text and label.get("text"):
            # Fall back to the literal text only when the case gave no parts.
            text = str(label["text"])
            notes.append("used literal 'text' because no requested part existed")
        return text, dropped, notes

    text = str(label.get("text", ""))
    return text, dropped, notes


# --------------------------------------------------------------------------
# planning
# --------------------------------------------------------------------------

def plan_label(label: dict, canvas, defaults, language: str):
    lid = str(label.get("id", "?"))
    box = label.get("box")
    if not box or len(box) != 4:
        # No measured box: derive a working region from the canvas.
        m = defaults["margin"]
        box = [m, m, max(canvas[0] - 2 * m, 1), max(canvas[1] - 2 * m, 1)]
        derived_box = True
    else:
        box = [float(v) for v in box]
        derived_box = False

    text, dropped, notes = select_parts(label, language)
    text = unicodedata.normalize("NFC", text)

    padding = float(label.get("padding", defaults["padding"]))
    fs_min = float(label.get("font_min", defaults["font_min"]))
    fs_max = float(label.get("font_max", defaults["font_max"]))
    ls = float(label.get("line_spacing", defaults["line_spacing"]))
    step = float(defaults["font_step"])
    align = str(label.get("align", defaults["align"]))
    if align not in ("left", "center", "right"):
        align = "left"

    avail_w = max(box[2] - 2 * padding, 1.0)
    avail_h = max(box[3] - 2 * padding, 1.0)

    atoms = atomize(text)

    def candidate(size):
        lines = wrap(atoms, avail_w / size)
        widest = max((w for _, w in lines), default=0.0)
        height = len(lines) * size * ls
        fits = (widest * size <= avail_w + 1e-6) and (height <= avail_h + 1e-6)
        return {
            "font_size_px": round(size, 2),
            "lines": lines,
            "widest_em": widest,
            "height_px": height,
            "fits": fits,
        }

    # Largest font size that fits; when nothing fits, the minimum size is used
    # and the plan reports the overflow instead of shrinking the text further.
    best = None
    n_steps = int(round((fs_max - fs_min) / step))
    for i in range(n_steps + 1):
        size = fs_max - i * step
        cand = candidate(size)
        if cand["fits"]:
            best = cand
            break
    if best is None:
        best = candidate(fs_min)

    size = best["font_size_px"]
    lines = best["lines"]
    total_h = best["height_px"]
    fits = best["fits"]

    # Vertical placement: centre the text block in the box.
    top = box[1] + (box[3] - total_h) / 2.0
    if top < box[1] + padding:
        top = box[1] + padding

    line_objs = []
    for i, (ltxt, lem) in enumerate(lines):
        wpx = lem * size
        if align == "left":
            x = box[0] + padding
        elif align == "right":
            x = box[0] + box[2] - padding - wpx
        else:
            x = box[0] + (box[2] - wpx) / 2.0
        line_objs.append({
            "index": i,
            "text": ltxt,
            "x": round(x, 2),
            "y": round(top + i * size * ls, 2),
            "line_height_px": round(size * ls, 2),
            "est_width_px": round(wpx, 2),
        })

    overflow_x = max(0.0, max((o["est_width_px"] for o in line_objs), default=0.0) - avail_w)
    overflow_y = max(0.0, total_h - avail_h)

    suggested = None
    if not fits:
        need_w = max((o["est_width_px"] for o in line_objs), default=0.0) + 2 * padding
        need_h = total_h + 2 * padding
        suggested = [
            round(box[0], 2),
            round(box[1], 2),
            round(max(box[2], need_w), 2),
            round(max(box[3], need_h), 2),
        ]
        notes.append(
            "text does not fit the given box at or above the minimum font size; "
            "enlarge the label region to the suggested box, do NOT shorten the text"
        )

    return {
        "id": lid,
        "box": [round(v, 2) for v in box],
        "box_derived": derived_box,
        "language_parts_used": (["zh", "en"] if language == "bilingual" else [language]),
        "dropped_parts": dropped,
        "full_text": text,
        "lines": line_objs,
        "font_size_px": size,
        "line_spacing": ls,
        "align": align,
        "anchor": str(label.get("anchor", "middle")),
        "est_total_height_px": round(total_h, 2),
        "fits": bool(fits),
        "overflow_x_px": round(overflow_x, 2),
        "overflow_y_px": round(overflow_y, 2),
        "suggested_box": suggested,
        "protected_qualifiers": extract_qualifiers(text),
        "notes": notes,
    }


# --------------------------------------------------------------------------
# qualifier extraction (shared with verify_labels.py)
# --------------------------------------------------------------------------

_GREEK = set(
    "\u03b1\u03b2\u03b3\u03b4\u03b5\u03b6\u03b7\u03b8\u03b9\u03ba\u03bb\u03bc"
    "\u03bd\u03be\u03c0\u03c1\u03c3\u03c4\u03c5\u03c6\u03c7\u03c8\u03c9"
    "\u0391\u0392\u0393\u0394\u0395\u0396\u0397\u0398\u0399\u039a\u039b\u039c"
    "\u039d\u039e\u03a0\u03a1\u03a3\u03a4\u03a5\u03a6\u03a7\u03a8\u03a9"
)
_QUAL_SYMBOLS = "\u00b1\u00d7\u00f7\u2248\u2264\u2265\u2260\u221d\u00b0\u00b5\u03bc"
_UNITS = (
    "nm", "um", "\u00b5m", "mm", "cm", "m", "km", "pm", "fs", "ns", "us", "\u00b5s",
    "ms", "s", "min", "h", "d", "K", "C", "F", "Pa", "kPa", "MPa", "GPa", "bar",
    "atm", "Torr", "eV", "keV", "MeV", "GeV", "TeV", "V", "mV", "kV", "A", "mA",
    "\u00b5A", "W", "kW", "mW", "J", "kJ", "mJ", "Hz", "kHz", "MHz", "GHz", "THz",
    "M", "mM", "\u00b5M", "nM", "pM", "mol", "mmol", "\u00b5mol", "g", "mg", "\u00b5g",
    "kg", "ng", "pg", "L", "mL", "\u00b5L", "nL", "rpm", "g", "%", "wt%", "at%",
    "vol%", "ppm", "ppb", "psi", "kN", "N", "mN", "\u00b0", "\u00b0C", "\u00b0F",
    "dB", "dBm", "S", "mS", "\u00b5S", "F", "pF", "nF", "\u00b5F", "mF", "T", "mT",
    "\u00b5T", "a.u.", "AU", "amu", "Da", "kDa", "bp", "kb", "Gy", "Sv",
)


def extract_qualifiers(text: str):
    """Return the list of scientific qualifiers present in ``text``.

    A qualifier is a unit, a numeric value with its operator, a plus/minus
    range, a subscript/superscript marker, a Greek symbol, or an explicit
    ``n =`` sample size. These are the tokens that must survive an edit.
    """
    import re
    found = []
    seen = set()

    def add(tok):
        t = tok.strip()
        if t and t not in seen:
            seen.add(t)
            found.append(t)

    for m in re.finditer(r"\d+(?:\.\d+)?(?:\s*[eE][+-]?\d+)?", text):
        add(m.group(0))
    for m in re.finditer(r"\u00b1\s*\d+(?:\.\d+)?", text):
        add(m.group(0))
    for m in re.finditer(r"\b[nN]\s*=\s*\d+", text):
        add(m.group(0))
    for m in re.finditer(r"\b\d+(?:\.\d+)?\s*[a-zA-Z\u00b5\u00b0%]{1,5}\b", text):
        unit = re.sub(r"^[\d.]+\s*", "", m.group(0))
        if unit in _UNITS:
            add(m.group(0).strip())
    for ch in text:
        if ch in _GREEK or ch in _QUAL_SYMBOLS:
            add(ch)
    _script_chars = (
        "\u2080\u2081\u2082\u2083\u2084\u2085\u2086\u2087\u2088\u2089"
        "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079"
        "\u207a\u207b"
    )
    for ch in _script_chars:
        if ch in text:
            add(ch)
    if "^" in text:
        add("^")
    if "_" in text:
        add("_")
    return found


# --------------------------------------------------------------------------
# overlap detection
# --------------------------------------------------------------------------

def rects_overlap(a, b, tol=0.0):
    return not (
        a[0] + a[2] <= b[0] + tol
        or b[0] + b[2] <= a[0] + tol
        or a[1] + a[3] <= b[1] + tol
        or b[1] + b[3] <= a[1] + tol
    )


def rendered_rect(entry):
    lines = entry["lines"]
    if not lines:
        return entry["box"]
    x0 = min(o["x"] for o in lines)
    x1 = max(o["x"] + o["est_width_px"] for o in lines)
    y0 = lines[0]["y"]
    y1 = y0 + entry["est_total_height_px"]
    return [x0, y0, max(x1 - x0, 0.0), max(y1 - y0, 0.0)]


# --------------------------------------------------------------------------
# prompt block
# --------------------------------------------------------------------------

def build_prompt_block(plan):
    lang_label = {
        "zh": "Chinese (zh) only",
        "en": "English (en) only",
        "bilingual": "bilingual Chinese + English",
    }.get(plan["output_language"], plan["output_language"])

    out = []
    out.append("Edit the supplied figure in place.")
    out.append("Render the label text exactly as quoted below; do not translate, "
               "do not abbreviate and do not drop units or symbols.")
    out.append("Required output language: %s." % lang_label)
    out.append("Change ONLY the labels listed below. Keep every other element "
               "(geometry, colours, arrows, indicators, layout relations) "
               "byte-for-byte identical in appearance.")
    for e in plan["labels"]:
        out.append("")
        out.append("Label id: %s" % e["id"])
        out.append("  region: x=%g y=%g w=%g h=%g"
                   % (e["box"][0], e["box"][1], e["box"][2], e["box"][3]))
        out.append("  text lines (use exactly, in this order):")
        for ln in e["lines"]:
            out.append("    - \"%s\"" % ln["text"])
        out.append("  font size: %g px, line spacing: %g, align: %s, anchor: %s"
                   % (e["font_size_px"], e["line_spacing"], e["align"], e["anchor"]))
        if not e["fits"]:
            out.append("  NOTE: enlarge this label region to x=%g y=%g w=%g h=%g; "
                       "the text must not be shortened."
                       % tuple(e["suggested_box"]))
    if plan["warnings"]:
        out.append("")
        out.append("Warnings:")
        for w in plan["warnings"]:
            out.append("  - %s" % w)
    return "\n".join(out)


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def build_request_from_case(case: dict):
    """Adapt a platform case.json (best effort) into a layout request."""
    labels = []
    for item in case.get("labels", case.get("target_labels", [])) or []:
        labels.append({
            "id": item.get("id") or item.get("label_id") or item.get("name"),
            "box": item.get("box") or item.get("bbox") or item.get("region"),
            "text": item.get("correct_text") or item.get("replacement")
                    or item.get("text"),
            "parts": item.get("parts") or item.get("bilingual"),
            "font_min": item.get("font_min"),
            "font_max": item.get("font_max"),
        })
    labels = [l for l in labels if l["id"] is not None]
    return {
        "case_id": case.get("case_id"),
        "source_image": case.get("source_image") or case.get("image"),
        "image_size": case.get("image_size") or case.get("canvas"),
        "output_language": case.get("output_language") or case.get("language") or "en",
        "labels": labels,
        # Carried through so that C6 ("protected non-target elements unchanged")
        # still has something to check when a platform case.json uses the
        # documented `protected_non_target` key instead of a ready-made request.
        "protected_non_target": case.get("protected_non_target")
                                 or case.get("protected_elements")
                                 or case.get("protected") or [],
        "output_contract": case.get("output_contract"),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Plan label layout for a text-correction / bilingual figure task.")
    ap.add_argument("request", help="layout request JSON, or a platform case.json")
    ap.add_argument("-o", "--out", help="write render plan here (default stdout)")
    ap.add_argument("--prompt-block", action="store_true",
                    help="print only the image-model instruction block "
                         "(also embedded in the plan as 'prompt_block')")
    ap.add_argument("--canvas", help="fallback canvas as WxH, e.g. 1200x800")
    ap.add_argument("--language", choices=LANGS,
                    help="override the required output language")
    ap.add_argument("--font-min", type=float, default=6.0)
    ap.add_argument("--font-max", type=float, default=14.0)
    ap.add_argument("--line-spacing", type=float, default=1.15)
    ap.add_argument("--padding", type=float, default=3.0)
    ap.add_argument("--align", default="left", choices=("left", "center", "right"))
    ap.add_argument("--margin", type=float, default=8.0)
    ap.add_argument("--version", action="version", version="plan_layout " + VERSION)
    args = ap.parse_args(argv)

    force_utf8_stdout()

    with open(args.request, "r", encoding="utf-8") as fh:
        raw = json.load(fh)

    if "labels" not in raw and ("target_labels" in raw or "output_contract" in raw):
        raw = build_request_from_case(raw)

    language = args.language or str(raw.get("output_language") or "en").lower()
    if language not in LANGS:
        if language in ("zh-en", "zh_en", "cn-en", "both", "\u4e2d\u82f1",
                        "\u53cc\u8bed", "bilingual"):
            language = "bilingual"
        else:
            language = "en"

    canvas = raw.get("image_size") or raw.get("canvas")
    if not canvas and args.canvas:
        parts = args.canvas.lower().split("x")
        canvas = [float(parts[0]), float(parts[1])]
    if not canvas:
        canvas = [1024.0, 768.0]
    canvas = [float(canvas[0]), float(canvas[1])]

    defaults = {
        "font_min": args.font_min,
        "font_max": args.font_max,
        "line_spacing": args.line_spacing,
        "padding": args.padding,
        "align": args.align,
        "margin": args.margin,
        "font_step": 0.5,
    }

    entries = [
        plan_label(lbl, canvas, defaults, language)
        for lbl in raw.get("labels", [])
    ]

    # overlap between rendered text blocks
    warnings = []
    for i in range(len(entries)):
        for j in range(i + 1, len(entries)):
            a = rendered_rect(entries[i])
            b = rendered_rect(entries[j])
            if rects_overlap(a, b):
                warnings.append(
                    "labels '%s' and '%s' overlap after layout; move one of them "
                    "or enlarge its box" % (entries[i]["id"], entries[j]["id"])
                )
    for e in entries:
        if not e["fits"]:
            warnings.append(
                "label '%s' overflows its box (x=%.1f px, y=%.1f px)"
                % (e["id"], e["overflow_x_px"], e["overflow_y_px"])
            )
        for pid in e["dropped_parts"]:
            warnings.append(
                "label '%s': language part '%s' was not requested by language "
                "'%s' and is not rendered" % (e["id"], pid["part"], language)
            )

    plan = {
        "schema": "g04-layout-plan/v1",
        "planner": "plan_layout.py " + VERSION,
        "case_id": raw.get("case_id"),
        "source_image": raw.get("source_image") or raw.get("image"),
        "canvas": canvas,
        "output_language": language,
        "defaults": defaults,
        "labels": entries,
        "protected_non_target": raw.get("protected_non_target", []),
        "warnings": warnings,
    }
    plan["prompt_block"] = build_prompt_block(plan)

    text = json.dumps(plan, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        if not args.prompt_block:
            print("wrote %s (%d labels, %d warning(s))"
                  % (args.out, len(entries), len(warnings)))
    if args.prompt_block:
        # stdout carries the instruction block and nothing else, so it can be
        # pasted straight into an image-edit call.
        print(plan["prompt_block"])
    elif not args.out:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
