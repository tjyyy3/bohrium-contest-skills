"""MathML/LaTeX formula extraction with symbol-provenance, dimensional, and numeric checks.

Only formulas, definitions, units, derivations, and numeric assignments that are
actually present in the supplied materials are extracted. Missing formulas,
definitions, units, or raw data are reported explicitly as missing; they are
never reconstructed or zero-filled.
"""
from __future__ import annotations

import ast
import json
import math
import re
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon",
    "ϵ": "epsilon", "ζ": "zeta", "η": "eta", "θ": "theta", "ϑ": "theta",
    "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu", "µ": "mu",
    "ν": "nu", "ξ": "xi", "ο": "omicron", "π": "pi", "ϖ": "varpi",
    "ρ": "rho", "ϱ": "rho", "σ": "sigma", "ς": "varsigma", "τ": "tau",
    "υ": "upsilon", "φ": "phi", "ϕ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
    "Γ": "Gamma", "Δ": "Delta", "Θ": "Theta", "Λ": "Lambda", "Ξ": "Xi",
    "Π": "Pi", "Σ": "Sigma", "Υ": "Upsilon", "Φ": "Phi", "Ψ": "Psi", "Ω": "Omega",
}
GREEK_NAMES = set(GREEK.values()) | {
    "varepsilon", "vartheta", "varphi", "varrho", "varsigma", "varpi", "nabla",
}
OPERATORS = {
    "×": r"\times", "·": r"\cdot", "÷": r"\div", "≤": r"\le", "≥": r"\ge",
    "≠": r"\ne", "±": r"\pm", "∓": r"\mp", "→": r"\to", "←": r"\leftarrow",
    "↔": r"\leftrightarrow", "⇒": r"\Rightarrow", "⇔": r"\Leftrightarrow",
    "∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∮": r"\oint",
    "∂": r"\partial", "∇": r"\nabla", "∞": r"\infty", "≈": r"\approx",
    "≡": r"\equiv", "∝": r"\propto", "≪": r"\ll", "≫": r"\gg",
    "∈": r"\in", "∉": r"\notin", "⊂": r"\subset", "⊆": r"\subseteq",
    "∪": r"\cup", "∩": r"\cap", "∀": r"\forall", "∃": r"\exists",
    "⟨": r"\langle", "⟩": r"\rangle", "‖": r"\|", "′": "'", "″": "''",
    "−": "-", "–": "-", "—": "-",
}
MATH_FUNCTIONS = {
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "log", "ln", "lg", "exp", "max", "min", "sup",
    "inf", "lim", "det", "tr", "rank", "var", "cov", "std", "arg", "argmin",
    "argmax", "erf", "diag", "sign", "mod", "Pr", "Re", "Im",
}
STOPWORDS = {
    "and", "the", "where", "with", "for", "that", "this", "which", "it",
    "is", "are", "was", "were", "be", "as", "in", "on", "of", "to", "by",
    "or", "an", "a", "we", "our", "can", "if", "all", "from", "into", "at",
    "eq", "eqn", "equation", "fig", "figure", "tab", "table", "sec", "section",
    "note", "value", "values", "here", "let", "define", "defined", "denotes",
    "represents", "such", "when", "then", "thus", "hence", "so", "not", "no",
}

# SI 7-dimensional vector: (M, L, T, I, Theta, N, J)
DIM_ZERO = (Fraction(0),) * 7
DIM_NAMES = ("M", "L", "T", "I", "Theta", "N", "J")


def _dim_add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def _dim_sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _dim_scale(a, k: Fraction):
    return tuple(x * k for x in a)


def _dim_fmt(d):
    parts = []
    for name, exp in zip(DIM_NAMES, d):
        if exp == 0:
            continue
        if exp == 1:
            parts.append(name)
        else:
            parts.append(f"{name}^{exp}")
    return "·".join(parts) if parts else "1 (dimensionless)"


def _d(m=0, l=0, t=0, i=0, th=0, n=0, j=0):
    return tuple(Fraction(v) for v in (m, l, t, i, th, n, j))


_UNIT_DIMS = {
    # Mass
    "kg": _d(m=1), "g": _d(m=1), "mg": _d(m=1), "ug": _d(m=1), "ng": _d(m=1), "t": _d(m=1), "lb": _d(m=1),
    # Length
    "m": _d(l=1), "km": _d(l=1), "dm": _d(l=1), "cm": _d(l=1), "mm": _d(l=1), "um": _d(l=1), "nm": _d(l=1), "angstrom": _d(l=1),
    # Time
    "s": _d(t=1), "sec": _d(t=1), "ms": _d(t=1), "us": _d(t=1), "ns": _d(t=1), "min": _d(t=1), "h": _d(t=1), "hr": _d(t=1), "d": _d(t=1), "day": _d(t=1),
    # Current, Temperature, Amount, Luminous
    "a": _d(i=1), "ma": _d(i=1), "ua": _d(i=1),
    "k": _d(th=1), "c": _d(th=1), "degc": _d(th=1), "f": _d(th=1),
    "mol": _d(n=1), "mmol": _d(n=1), "umol": _d(n=1), "nmol": _d(n=1),
    "cd": _d(j=1),
    # Volume & area
    "l": _d(l=3), "ml": _d(l=3), "ul": _d(l=3), "dl": _d(l=3),
    # Derived mechanical / electromagnetic / concentration
    "hz": _d(t=-1), "khz": _d(t=-1), "mhz": _d(t=-1), "ghz": _d(t=-1),
    "n": _d(m=1, l=1, t=-2), "kn": _d(m=1, l=1, t=-2),
    "pa": _d(m=1, l=-1, t=-2), "kpa": _d(m=1, l=-1, t=-2), "mpa": _d(m=1, l=-1, t=-2), "gpa": _d(m=1, l=-1, t=-2), "bar": _d(m=1, l=-1, t=-2), "atm": _d(m=1, l=-1, t=-2), "mmhg": _d(m=1, l=-1, t=-2),
    "j": _d(m=1, l=2, t=-2), "kj": _d(m=1, l=2, t=-2), "mj": _d(m=1, l=2, t=-2), "cal": _d(m=1, l=2, t=-2), "kcal": _d(m=1, l=2, t=-2), "ev": _d(m=1, l=2, t=-2),
    "w": _d(m=1, l=2, t=-3), "kw": _d(m=1, l=2, t=-3), "mw": _d(m=1, l=2, t=-3),
    "coulomb": _d(t=1, i=1), "v": _d(m=1, l=2, t=-3, i=-1), "mv": _d(m=1, l=2, t=-3, i=-1), "kv": _d(m=1, l=2, t=-3, i=-1),
    "ohm": _d(m=1, l=2, t=-3, i=-2), "s_cond": _d(m=-1, l=-2, t=3, i=2),
    "f_cap": _d(m=-1, l=-2, t=4, i=2), "h_ind": _d(m=1, l=2, t=-2, i=-2), "tesla": _d(m=1, t=-2, i=-1),
    "molar": _d(l=-3, n=1), "mmolar": _d(l=-3, n=1), "umolar": _d(l=-3, n=1),
    # Dimensionless
    "1": DIM_ZERO, "dimensionless": DIM_ZERO, "unitless": DIM_ZERO, "无量纲": DIM_ZERO, "%": DIM_ZERO, "ppm": DIM_ZERO, "ppb": DIM_ZERO, "rad": DIM_ZERO, "deg": DIM_ZERO,
}
_UNIT_CASE_EXACT = {
    "M": _d(l=-3, n=1), "mM": _d(l=-3, n=1), "µM": _d(l=-3, n=1), "uM": _d(l=-3, n=1), "nM": _d(l=-3, n=1),
    "C": _d(t=1, i=1), "F": _d(m=-1, l=-2, t=4, i=2), "H": _d(m=1, l=2, t=-2, i=-2),
    "T": _d(m=1, t=-2, i=-1), "S": _d(m=-1, l=-2, t=3, i=2),
    "A": _d(i=1), "mA": _d(i=1), "V": _d(m=1, l=2, t=-3, i=-1), "W": _d(m=1, l=2, t=-3),
    "J": _d(m=1, l=2, t=-2), "N": _d(m=1, l=1, t=-2), "K": _d(th=1), "L": _d(l=3),
    "Ω": _d(m=1, l=2, t=-3, i=-2),
}


def parse_unit_dimension(unit_str):
    """Parse a unit expression like 'kg·m^2/s^2' into an SI dimension tuple, or None."""
    if not unit_str or not isinstance(unit_str, str):
        return None
    s = unit_str.strip()
    if not s:
        return None
    s = s.replace("µ", "u").replace("μ", "u").replace("°C", "degC").replace("℃", "degC")
    s = s.replace("²", "^2").replace("³", "^3").replace("⁻¹", "^-1").replace("⁻²", "^-2").replace("⁻³", "^-3")
    s = s.replace("−", "-").replace("–", "-")
    if s.lower() in ("dimensionless", "unitless", "无量纲", "1", "%", "ppm", "ppb", "rad", "deg"):
        return DIM_ZERO
    # Split numerator and denominator on top-level '/'
    if "/" in s:
        parts = s.split("/")
        if len(parts) == 2:
            num = parse_unit_dimension(parts[0].strip("() "))
            den = parse_unit_dimension(parts[1].strip("() "))
            if num is not None and den is not None:
                return _dim_sub(num, den)
            return None
        # Chained a/b/c -> left-associative
        acc = parse_unit_dimension(parts[0].strip("() "))
        if acc is None:
            return None
        for p in parts[1:]:
            d = parse_unit_dimension(p.strip("() "))
            if d is None:
                return None
            acc = _dim_sub(acc, d)
        return acc
    tokens = [t for t in re.split(r"[\s·*⋅]+", s) if t]
    if not tokens:
        return None
    acc = DIM_ZERO
    for tok in tokens:
        m = re.match(r"^([A-Za-zΩ%°]+)(?:\^(-?\d+)|(-?\d+))?$", tok)
        if not m:
            return None
        base, exp1, exp2 = m.group(1), m.group(2), m.group(3)
        exp = int(exp1 if exp1 is not None else (exp2 if exp2 is not None else "1"))
        dim = _UNIT_CASE_EXACT.get(base)
        if dim is None:
            dim = _UNIT_DIMS.get(base.lower())
        if dim is None:
            return None
        acc = _dim_add(acc, _dim_scale(dim, Fraction(exp)))
    return acc


def _strip_ns(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _join_latex(parts):
    """Join LaTeX fragments without fusing '\\cmd' into following letters."""
    out = []
    for p in parts:
        if not p:
            continue
        if out:
            prev = out[-1]
            if re.search(r"\\[A-Za-z]+$", prev) and re.match(r"^[A-Za-z0-9]", p):
                out.append(" ")
        out.append(p)
    return "".join(out)


def _needs_script_braces(el, rendered):
    tag = _strip_ns(el.tag)
    if tag in ("mrow", "mstyle", "mpadded") and len(list(el)) > 1:
        if not (rendered.startswith("(") and rendered.endswith(")")) and not (rendered.startswith(r"\left") and rendered.endswith(r"\right)")):
            return True
    if tag in ("msup", "msub", "msubsup"):
        return True
    return False


def _mtext(el):
    """Convert a MathML element to a structure-preserving LaTeX string."""
    tag = _strip_ns(el.tag)
    if tag in ("mphantom", "annotation", "annotation-xml"):
        return ""
    if tag == "semantics":
        for c in el:
            if _strip_ns(c.tag) not in ("annotation", "annotation-xml"):
                return _mtext(c)
        return ""
    if tag in ("math", "mrow", "mstyle", "mpadded"):
        return _join_latex([_mtext(c) for c in el])
    if tag in ("mi", "mn", "mo", "ms"):
        s = (el.text or "").strip()
        if not s:
            return ""
        if tag == "mo" and s in OPERATORS:
            return OPERATORS[s]
        if s in GREEK:
            return "\\" + GREEK[s]
        # Replace inline Greek chars if any
        if any(ch in GREEK for ch in s):
            s = "".join(("\\" + GREEK[ch] + " ") if ch in GREEK else ch for ch in s).strip()
            return s
        if tag == "mi" and len(s) > 1 and s.isalpha():
            return r"\mathrm{" + s + "}"
        return s
    if tag == "mtext":
        raw = (el.text or "").strip("\r\n")
        if not raw:
            return ""
        if not raw.strip():
            return " "
        esc = raw.replace("{", r"\{").replace("}", r"\}")
        return r"\text{" + esc + "}"
    if tag == "mfrac":
        ch = list(el)
        if len(ch) >= 2:
            return r"\frac{" + _mtext(ch[0]) + "}{" + _mtext(ch[1]) + "}"
    if tag in ("msup", "msub", "msubsup"):
        ch = list(el)
        base = _mtext(ch[0]) if ch else ""
        if ch and _needs_script_braces(ch[0], base):
            base = "{" + base + "}"
        if tag == "msup" and len(ch) >= 2:
            return base + "^{" + _mtext(ch[1]) + "}"
        if tag == "msub" and len(ch) >= 2:
            return base + "_{" + _mtext(ch[1]) + "}"
        if len(ch) >= 3:
            return base + "_{" + _mtext(ch[1]) + "}^{" + _mtext(ch[2]) + "}"
    if tag == "msqrt":
        return r"\sqrt{" + _join_latex([_mtext(c) for c in el]) + "}"
    if tag == "mroot":
        ch = list(el)
        return r"\sqrt[" + (_mtext(ch[1]) if len(ch) > 1 else "") + "]{" + (_mtext(ch[0]) if ch else "") + "}"
    if tag == "mfenced":
        op = el.attrib.get("open", "(")
        cl = el.attrib.get("close", ")")
        seps = el.attrib.get("separators", ",")
        def _delim(d):
            if d == "":
                return "."
            if d in ("{", "}"):
                return "\\" + d
            if d == "|":
                return "|"
            return d
        kids = [_mtext(c) for c in el]
        if seps and len(kids) > 1:
            sep_list = list(seps.replace(" ", "")) or [""]
            body_parts = []
            for idx, k in enumerate(kids):
                if idx > 0:
                    sep = sep_list[min(idx - 1, len(sep_list) - 1)]
                    body_parts.append(sep + " " if sep else " ")
                body_parts.append(k)
            body = "".join(body_parts)
        else:
            body = _join_latex(kids)
        return rf"\left{_delim(op)}{body}\right{_delim(cl)}"
    if tag == "mtable":
        rows = [" & ".join(_mtext(c) for c in row) for row in el if _strip_ns(row.tag) == "mtr"]
        return r"\begin{matrix}" + r" \\ ".join(rows) + r"\end{matrix}"
    if tag in ("mtr", "mtd"):
        return _join_latex([_mtext(c) for c in el])
    if tag == "mspace":
        return r"\,"
    if tag in ("munder", "mover", "munderover"):
        ch = list(el)
        base = _mtext(ch[0]) if ch else ""
        if tag == "munder" and len(ch) >= 2:
            return base + "_{" + _mtext(ch[1]) + "}"
        if tag == "mover" and len(ch) >= 2:
            accent = _mtext(ch[1]).strip()
            accent_map = {
                "^": r"\hat", "ˆ": r"\hat", "¯": r"\bar", "ˉ": r"\bar",
                r"\to": r"\vec", "→": r"\vec", "~": r"\tilde", "˜": r"\tilde",
                "˙": r"\dot", "¨": r"\ddot",
            }
            if accent in accent_map:
                return f"{accent_map[accent]}{{{base}}}"
            return base + "^{" + accent + "}"
        if tag == "munderover" and len(ch) >= 3:
            return base + "_{" + _mtext(ch[1]) + "}^{" + _mtext(ch[2]) + "}"
        if len(ch) >= 2:
            return base + "^{" + _mtext(ch[1]) + "}"
    if tag == "mmultiscripts":
        ch = list(el)
        if not ch:
            return ""
        base = _mtext(ch[0])
        post, pre = [], []
        in_pre = False
        for c in ch[1:]:
            if _strip_ns(c.tag) == "mprescripts":
                in_pre = True
                continue
            (pre if in_pre else post).append("" if _strip_ns(c.tag) == "none" else _mtext(c))
        res = ""
        for i in range(0, len(pre), 2):
            sub = pre[i]
            sup = pre[i + 1] if i + 1 < len(pre) else ""
            if sub or sup:
                res += "{}" + (f"_{{{sub}}}" if sub else "") + (f"^{{{sup}}}" if sup else "")
        res += base
        for i in range(0, len(post), 2):
            sub = post[i]
            sup = post[i + 1] if i + 1 < len(post) else ""
            if sub:
                res += f"_{{{sub}}}"
            if sup:
                res += f"^{{{sup}}}"
        return res
    if tag == "menclose":
        inner = _join_latex([_mtext(c) for c in el])
        if "radical" in el.attrib.get("notation", ""):
            return r"\sqrt{" + inner + "}"
        return inner
    return _join_latex([_mtext(c) for c in el])


def _extract_tex_annotation(math_el):
    for c in math_el.iter():
        if _strip_ns(c.tag) == "annotation":
            enc = (c.attrib.get("encoding") or "").lower()
            if "tex" in enc and (c.text or "").strip():
                return (c.text or "").strip()
    return None


def _symbols_from_latex(expr, known_multi=None):
    """Extract candidate mathematical symbols without splitting Greek names or macros."""
    known_multi = set(known_multi or ())
    out = set()
    s = str(expr or "")
    s = re.sub(r"\\(?:begin|end)\{[^}]*\}", " ", s)
    s = re.sub(r"\\text\{[^}]*\}", " ", s)
    # Remove formatting / operator commands before symbol extraction
    s = re.sub(
        r"\\(?:frac|sqrt|left|right|cdot|times|div|sum|prod|int|oint|partial|"
        r"le|ge|ne|pm|mp|to|leftarrow|leftrightarrow|Rightarrow|Leftrightarrow|"
        r"approx|equiv|propto|ll|gg|in|notin|subset|subseteq|cup|cap|forall|exists|"
        r"langle|rangle|hat|bar|vec|tilde|dot|ddot|,|;|!)\b",
        " ",
        s,
    )
    # Capture \mathrm{...} atomic identifiers
    def _keep_mathrm(m):
        tok = m.group(1).strip()
        if tok and tok not in MATH_FUNCTIONS:
            out.add(tok)
        return " "
    s = re.sub(r"\\mathrm\{([A-Za-z][A-Za-z0-9_]*)\}", _keep_mathrm, s)
    # Capture Greek LaTeX commands atomically before splitting adjacent italic letters
    def _keep_greek(m):
        cmd = m.group(1)
        if cmd in GREEK_NAMES:
            out.add(cmd)
            return " "
        if cmd in MATH_FUNCTIONS:
            return " "
        return " " + cmd + " "
    s = re.sub(r"\\([A-Za-z]+)", _keep_greek, s)
    # Replace bare Unicode Greek characters
    for gch, gname in GREEK.items():
        if gch in s:
            out.add(gname)
            s = s.replace(gch, " ")
    # Capture explicit subscripted identifiers like T_{eff}, k_{B}, x_i, E_0
    def _keep_sub(m):
        base = m.group(1)
        sub = m.group(2)
        if base and base not in MATH_FUNCTIONS:
            out.add(f"{base}_{{{sub}}}" if len(sub) > 1 else f"{base}_{sub}")
        return " "
    s = re.sub(r"\b([A-Za-z])_\{([A-Za-z0-9]+)\}", _keep_sub, s)
    s = re.sub(r"\b([A-Za-z])_([A-Za-z0-9])\b", _keep_sub, s)

    for tok in re.findall(r"[A-Za-z][A-Za-z0-9_]*", s):
        if tok in MATH_FUNCTIONS:
            continue
        if tok in GREEK_NAMES or tok in known_multi:
            out.add(tok)
        elif tok.isalpha() and 2 <= len(tok) <= 4:
            # Adjacent single-letter MathML <mi> nodes (e.g. <mi>m</mi><mi>c</mi> -> mc)
            out.update(tok)
        else:
            out.add(tok)
    return out


def _clean_xml_text(el):
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def _xml_locator_and_meta(el, parent_map, idx):
    ancestors = []
    cur = el
    sec_title = None
    disp_id = None
    label_txt = None
    source_id = el.attrib.get("id") or el.attrib.get("{http://www.w3.org/XML/1998/namespace}id") or el.attrib.get("source-id")
    while cur is not None:
        tag = _strip_ns(cur.tag)
        cid = cur.attrib.get("id") or cur.attrib.get("{http://www.w3.org/XML/1998/namespace}id") or cur.attrib.get("source-id")
        if tag in ("disp-formula", "inline-formula", "formula", "equation", "eqn"):
            if cid and not disp_id:
                disp_id = cid
            if not label_txt:
                lbl = cur.find("./label") or cur.find("./{*}label")
                if lbl is not None and _clean_xml_text(lbl):
                    label_txt = _clean_xml_text(lbl)
        if tag == "sec" and sec_title is None:
            ttl = cur.find("./title") or cur.find("./{*}title")
            if ttl is not None and _clean_xml_text(ttl):
                sec_title = _clean_xml_text(ttl)[:60]
        if tag in ("sec", "disp-formula", "inline-formula", "formula", "equation", "math"):
            ancestors.append(f"{tag}[@id='{cid}']" if cid else tag)
        cur = parent_map.get(cur)
    ancestors.reverse()
    loc = "/".join(ancestors) if ancestors else f"math#{idx}"
    if sec_title and not any("sec[" in a for a in ancestors):
        loc = f"sec[{sec_title}]/{loc}"
    if label_txt:
        loc = f"{loc} ({label_txt})"
    fid = source_id or disp_id or f"formula-{idx}"
    return fid, loc, label_txt


def parse_xml_document(text, path):
    """Parse publisher XML / formula XML into formulas, definitions, and prose lines."""
    formulas = []
    xml_defs = []
    prose_lines = []
    try:
        root = ET.fromstring(text)
    except Exception:
        return None
    parent_map = {c: p for p in root.iter() for c in p}
    # Extract formulas from <math> elements (and <tex-math> when no <math> sibling)
    math_parents = set()
    m_idx = 0
    for el in root.iter():
        if _strip_ns(el.tag) == "math":
            m_idx += 1
            latex = _mtext(el).strip()
            if not latex:
                continue
            fid, loc, label_txt = _xml_locator_and_meta(el, parent_map, m_idx)
            p = parent_map.get(el)
            if p is not None:
                math_parents.add(p)
                gp = parent_map.get(p)
                if gp is not None:
                    math_parents.add(gp)
            rec = {
                "formula_id": fid,
                "latex": latex,
                "source": {"source_id": path, "locator": loc},
                "variables": sorted(_symbols_from_latex(latex)),
            }
            if label_txt:
                rec["label"] = label_txt
            tex_ann = _extract_tex_annotation(el)
            if tex_ann:
                rec["tex_annotation"] = tex_ann
            formulas.append(rec)
    for el in root.iter():
        if _strip_ns(el.tag) == "tex-math":
            p = parent_map.get(el)
            if p in math_parents:
                continue
            tex = _clean_xml_text(el)
            if tex:
                m_idx += 1
                fid, loc, label_txt = _xml_locator_and_meta(el, parent_map, m_idx)
                rec = {
                    "formula_id": fid,
                    "latex": tex,
                    "source": {"source_id": path, "locator": loc},
                    "variables": sorted(_symbols_from_latex(tex)),
                }
                if label_txt:
                    rec["label"] = label_txt
                formulas.append(rec)
    # Extract JATS/XML <def-item><term>...</term><def>...</def></def-item>
    for idx, item in enumerate(root.iter(), 1):
        if _strip_ns(item.tag) == "def-item":
            term_el = item.find("./term") or item.find("./{*}term")
            def_el = item.find("./def") or item.find("./{*}def")
            if term_el is not None and def_el is not None:
                sym = _clean_xml_text(term_el).strip("$() ")
                defn = _clean_xml_text(def_el)
                if sym and defn:
                    xml_defs.append({
                        "symbol": sym,
                        "definition": defn,
                        "source_id": path,
                        "locator": f"def-item#{idx}",
                        "quote": f"{sym}: {defn}"[:220],
                    })
    # Extract clean prose paragraphs/titles with locators
    p_idx = 0
    for el in root.iter():
        tag = _strip_ns(el.tag)
        if tag in ("p", "title", "caption", "abstract"):
            txt = _clean_xml_text(el)
            if txt:
                p_idx += 1
                cid = el.attrib.get("id") or el.attrib.get("{http://www.w3.org/XML/1998/namespace}id")
                loc = f"{tag}[@id='{cid}']" if cid else f"{tag}#{p_idx}"
                prose_lines.append((path, loc, txt))
    return formulas, xml_defs, prose_lines


def parse_mathml(text, path):
    """Return formula records from XML/MathML or TeX-like text."""
    parsed_xml = parse_xml_document(text, path)
    if parsed_xml is not None:
        formulas, _, _ = parsed_xml
        if formulas:
            return formulas
    formulas = []
    # Inline MathML embedded in Markdown/HTML/JSON text
    for m in re.finditer(r"<(?:[A-Za-z0-9_]+:)?math\b.*?</(?:[A-Za-z0-9_]+:)?math>", text, flags=re.S | re.I):
        try:
            frag = ET.fromstring(m.group(0))
        except Exception:
            continue
        line_no = text[:m.start()].count("\n") + 1
        for el in frag.iter():
            if _strip_ns(el.tag) == "math":
                latex = _mtext(el).strip()
                if latex:
                    fid = el.attrib.get("id") or el.attrib.get("{http://www.w3.org/XML/1998/namespace}id") or f"formula-{len(formulas)+1}"
                    rec = {
                        "formula_id": fid,
                        "latex": latex,
                        "source": {"source_id": path, "locator": f"line {line_no} (char {m.start()})"},
                        "variables": sorted(_symbols_from_latex(latex)),
                    }
                    tex_ann = _extract_tex_annotation(el)
                    if tex_ann:
                        rec["tex_annotation"] = tex_ann
                    formulas.append(rec)
    if formulas:
        return formulas
    # Text/LaTeX fallback: display math, \[...\], \(...\), and explicit LaTeX equation lines.
    lines = text.splitlines()
    for i, line in enumerate(lines, 1):
        candidates = re.findall(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]|\\\((.+?)\\\)", line)
        found = [next(x for x in c if x) for c in candidates if any(c)]
        if "=" in line and "\\" in line and not found:
            found = [line.strip()]
        for expr in found:
            expr = expr.strip()
            if not expr:
                continue
            formulas.append({
                "formula_id": f"formula-{len(formulas)+1}",
                "latex": expr,
                "source": {"source_id": path, "locator": f"line {i}"},
                "variables": sorted(_symbols_from_latex(expr)),
            })
    return formulas


def collect_files(input_dir):
    input_dir = Path(input_dir)
    text_ext = {".xml", ".html", ".xhtml", ".json", ".txt", ".md", ".tex", ".yaml", ".yml", ".csv", ".tsv"}
    for p in sorted(input_dir.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix.lower() in text_ext:
            if p.name in ("case.json", "task.json"):
                continue
            yield p


def _normalize_prose_for_defs(line):
    """Strip inline $...$ / \\(...\\) delimiters around short symbols for regex matching."""
    s = re.sub(r"\\\(([^()]{1,32})\\\)", lambda m: m.group(1).strip(), line)
    s = re.sub(r"\$([^$\n]{1,32})\$", lambda m: m.group(1).strip(), s)
    s = s.replace("\\", "")
    return s


def _normalize_symbol_token(sym):
    s = sym.strip().strip("$`")
    if s.startswith("\\"):
        s = s[1:]
    for gch, gname in GREEK.items():
        if s == gch:
            return gname
    return s


def extract_definitions(prose_records):
    """Find explicit symbol definitions in prose with exact source locators."""
    defs = {}
    # Sentence boundary avoids splitting decimals like 3.0.
    end = r"(?:(?<!\d)\.(?!\d)|[;。\n])"
    pats = [
        (r"(?i)\b(?:where|with|here|let)\s+([A-Za-zα-ωΑ-Ω][A-Za-z0-9_{}]*)\s+(?:is defined as|stands for|represents|denotes|means|is|be)\s+([^;。\n]{3,180}?)(?=" + end + r"|$)", "defined_in_text"),
        (r"(?:其中|式中|记|令|设)\s*([A-Za-zα-ωΑ-Ω][A-Za-z0-9_{}]*)\s*(?:定义为|表示|代表|指|为|是)\s*([^。；;\n]{2,140}?)(?=[。；;\n]|$)", "defined_in_text"),
        (r"([A-Za-zα-ωΑ-Ω][A-Za-z0-9_{}]*)\s*(?:定义为|表示|代表)\s*([^。；;\n]{2,140}?)(?=[。；;\n]|$)", "defined_in_text"),
        (r"(?i)\b([A-Za-zα-ωΑ-Ω][A-Za-z0-9_{}]*)\s+(?:denotes|represents|is defined as|is the|is a|is an)\s+([^;。\n]{3,180}?)(?=" + end + r"|$)", "defined_in_text"),
        (r"^\s*[-*]?\s*([A-Za-zα-ωΑ-Ω][A-Za-z0-9_{}]*)\s*[:：—–]\s*([^;。\n]{3,180}?)(?=" + end + r"|$)", "defined_in_text"),
    ]
    for source_id, locator, raw_line in prose_records:
        cleaned = _normalize_prose_for_defs(raw_line)
        for pat, status in pats:
            for m in re.finditer(pat, cleaned):
                sym = _normalize_symbol_token(m.group(1))
                meaning = m.group(2).strip().rstrip(".,;。；")
                if not sym or sym.lower() in STOPWORDS or len(meaning) < 2:
                    continue
                entry = defs.setdefault(sym, {
                    "definitions": [],
                    "definition_status": status,
                    "first_defined_at": {"source_id": source_id, "locator": locator},
                    "quotes": [],
                })
                if meaning[:200] not in entry["definitions"]:
                    entry["definitions"].append(meaning[:200])
                q = raw_line.strip()[:220]
                if q and q not in entry["quotes"]:
                    entry["quotes"].append(q)
    return defs


_EXPLICIT_UNIT_TOKENS = (
    r"(?:kg|g|mg|µg|ug|ng|t|lb|km|dm|cm|mm|µm|um|nm|m|s|sec|ms|µs|us|ns|min|h|hr|d|day|"
    r"Hz|kHz|MHz|GHz|N|kN|Pa|kPa|MPa|GPa|bar|atm|mmHg|J|kJ|MJ|cal|kcal|eV|W|kW|MW|"
    r"C|V|mV|kV|A|mA|µA|uA|Ω|Ohm|K|°C|℃|°F|mol|mmol|µmol|umol|nmol|L|mL|µL|uL|"
    r"M|mM|µM|uM|nM|cd|rad|deg|%|ppm|ppb|dimensionless|unitless|无量纲)"
)


def extract_unit_from_def(definition):
    """Extract an explicit unit from definition text without matching random words."""
    if not definition:
        return None, "not_stated"
    # 1) Explicit unit phrase: "in J", "in m/s^2", "units: kg", "单位为 kg"
    m = re.search(
        r"(?i)(?:\bin|\bunits?(?:\s+of)?|\bmeasured in|单位[为是：:]?)\s*"
        r"((?:" + _EXPLICIT_UNIT_TOKENS + r")(?:(?:\s*[·*/]\s*|\s+)(?:[A-Za-z0-9μµ°ΩÅ%^²³⁻¹⁻²⁻³\-]+))*)",
        definition,
    )
    if m:
        cand = m.group(1).strip().rstrip(".,;。；")
        cand = re.sub(r"\s+(?:and|or|with|where|when|for|at|from|to)$", "", cand, flags=re.I)
        if parse_unit_dimension(cand) is not None or re.search(_EXPLICIT_UNIT_TOKENS, cand):
            return cand, "stated_in_text"
    # 2) Parenthesized or bracketed unit: "(kg)", "[m/s]", "（J/mol）"
    for m in re.finditer(r"[\(\[（]\s*(?:units?[:：]?\s*)?([A-Za-z0-9μµ°ΩÅ%·/*^²³⁻¹⁻²⁻³\-]+)\s*[\)\]）]", definition):
        cand = m.group(1).strip()
        if parse_unit_dimension(cand) is not None:
            return cand, "stated_in_text"
    return None, "not_stated"


def extract_range_from_text(sym, text):
    """Extract explicit domain/range constraints for symbol sym if present."""
    esc = re.escape(sym)
    pats = [
        rf"\b{esc}\s*(?:>=|<=|>|<|≥|≤)\s*[-+]?\d+(?:\.\d+)?(?:\s*(?:and|,)\s*{esc}\s*(?:>=|<=|>|<|≥|≤)\s*[-+]?\d+(?:\.\d+)?)?",
        rf"[-+]?\d+(?:\.\d+)?\s*(?:<=|<|≤)\s*{esc}\s*(?:<=|<|≤)\s*[-+]?\d+(?:\.\d+)?",
        rf"\b{esc}\s*(?:∈|\\in)\s*[\[\(][^\]\)\n]{{1,40}}[\]\)]",
    ]
    for pat in pats:
        m = re.search(pat, text)
        if m:
            return m.group(0).strip(), "stated_in_text"
    return None, "not_stated"


# ---------------------------------------------------------------------------
# Safe algebraic expression parser (for dimensional analysis & numeric checks)
# ---------------------------------------------------------------------------

def _latex_to_python_expr(latex):
    """Convert a simple algebraic LaTeX expression into a Python AST-parseable string."""
    s = str(latex or "").strip()
    s = re.sub(r"\\left\s*([(\[{|])", r"\1", s)
    s = re.sub(r"\\right\s*([)\]}|])", r"\1", s)
    s = re.sub(r"\\text\{[^}]*\}", "", s)
    s = re.sub(r"\\mathrm\{([A-Za-z0-9_]+)\}", r"\1", s)
    # Expand \frac{a}{b} iteratively for nested fractions
    for _ in range(8):
        m = re.search(r"\\frac\s*\{", s)
        if not m:
            break
        def _extract_brace(text, pos):
            if pos >= len(text) or text[pos] != "{":
                return None, pos
            depth, i = 0, pos
            while i < len(text):
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        return text[pos + 1:i], i + 1
                i += 1
            return None, pos
        num, p1 = _extract_brace(s, m.end() - 1)
        while p1 < len(s) and s[p1].isspace():
            p1 += 1
        den, p2 = _extract_brace(s, p1)
        if num is None or den is None:
            break
        s = s[:m.start()] + f"(({num})/({den}))" + s[p2:]
    s = re.sub(r"\\sqrt\s*\{([^{}]+)\}", r"sqrt(\1)", s)
    s = s.replace(r"\cdot", "*").replace(r"\times", "*").replace(r"\div", "/")
    s = s.replace("·", "*").replace("×", "*").replace("÷", "/")
    s = s.replace("−", "-").replace("–", "-")
    # Subscripted identifiers like T_{eff} or x_i -> T_eff, x_i
    s = re.sub(r"([A-Za-z])_\{([A-Za-z0-9]+)\}", r"\1_\2", s)
    # Exponents: ^{...} or ^2 -> **(...)
    s = re.sub(r"\^\{([^{}]+)\}", r"**(\1)", s)
    s = re.sub(r"\^([A-Za-z0-9])", r"**\1", s)
    # Greek \alpha -> alpha
    s = re.sub(r"\\([A-Za-z]+)", lambda m: m.group(1), s)
    for gch, gname in GREEK.items():
        s = s.replace(gch, gname)
    s = s.replace("{", "(").replace("}", ")")
    # Reject obvious non-algebraic operators
    if any(tok in s for tok in ("sum", "prod", "int", "oint", "partial", "nabla", "matrix")):
        return None
    # Insert implicit multiplication carefully:
    # 2x -> 2*x, )x -> )*x, )( -> )*(, x( -> x*( (when x not a function)
    s = re.sub(r"(\d)\s*([A-Za-z(])", r"\1*\2", s)
    s = re.sub(r"(\))\s*([A-Za-z0-9(])", r"\1*\2", s)
    # Split adjacent multi-letter bare tokens only if not function/Greek/subscripted
    def _split_adj(m):
        tok = m.group(0)
        if tok in MATH_FUNCTIONS or tok in GREEK_NAMES or "_" in tok or tok in ("sqrt", "abs", "pi", "e"):
            return tok
        if tok.isalpha() and 2 <= len(tok) <= 4:
            return "*".join(tok)
        return tok
    s = re.sub(r"[A-Za-z][A-Za-z0-9_]*", _split_adj, s)
    return s


def _eval_dim_ast(node, var_dims):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return DIM_ZERO, float(node.value)
    if isinstance(node, ast.Name):
        if node.id in ("pi", "e"):
            return DIM_ZERO, math.pi if node.id == "pi" else math.e
        if node.id not in var_dims or var_dims[node.id] is None:
            raise KeyError(node.id)
        return var_dims[node.id], None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        d, v = _eval_dim_ast(node.operand, var_dims)
        return d, (-v if v is not None and isinstance(node.op, ast.USub) else v)
    if isinstance(node, ast.BinOp):
        dl, vl = _eval_dim_ast(node.left, var_dims)
        dr, vr = _eval_dim_ast(node.right, var_dims)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            if dl != dr:
                raise ValueError(f"additive dimension mismatch: {_dim_fmt(dl)} vs {_dim_fmt(dr)}")
            val = (vl + vr if isinstance(node.op, ast.Add) else vl - vr) if (vl is not None and vr is not None) else None
            return dl, val
        if isinstance(node.op, ast.Mult):
            val = vl * vr if (vl is not None and vr is not None) else None
            return _dim_add(dl, dr), val
        if isinstance(node.op, ast.Div):
            val = (vl / vr if vr != 0 else None) if (vl is not None and vr is not None) else None
            return _dim_sub(dl, dr), val
        if isinstance(node.op, ast.Pow):
            if dr != DIM_ZERO or vr is None:
                raise ValueError("non-dimensionless or symbolic exponent")
            return _dim_scale(dl, Fraction(str(vr)).limit_denominator(12)), (vl ** vr if vl is not None else None)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and len(node.args) == 1:
        da, va = _eval_dim_ast(node.args[0], var_dims)
        if node.func.id == "sqrt":
            return _dim_scale(da, Fraction(1, 2)), (math.sqrt(va) if va is not None and va >= 0 else None)
        if node.func.id == "abs":
            return da, (abs(va) if va is not None else None)
        if da != DIM_ZERO:
            raise ValueError(f"{node.func.id} requires dimensionless argument, got {_dim_fmt(da)}")
        return DIM_ZERO, None
    raise ValueError("unsupported AST construct")


def _eval_num_ast(node, env):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id == "pi":
            return math.pi
        if node.id == "e":
            return math.e
        if node.id not in env:
            raise KeyError(node.id)
        return float(env[node.id])
    if isinstance(node, ast.UnaryOp):
        v = _eval_num_ast(node.operand, env)
        return v if isinstance(node.op, ast.UAdd) else -v
    if isinstance(node, ast.BinOp):
        a = _eval_num_ast(node.left, env)
        b = _eval_num_ast(node.right, env)
        if isinstance(node.op, ast.Add):
            return a + b
        if isinstance(node.op, ast.Sub):
            return a - b
        if isinstance(node.op, ast.Mult):
            return a * b
        if isinstance(node.op, ast.Div):
            if b == 0:
                raise ZeroDivisionError("division by zero")
            return a / b
        if isinstance(node.op, ast.Pow):
            return a ** b
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and len(node.args) == 1:
        fn_map = {
            "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
            "exp": math.exp, "log": math.log, "ln": math.log, "abs": abs,
        }
        if node.func.id not in fn_map:
            raise ValueError(f"unsupported function {node.func.id}")
        return float(fn_map[node.func.id](_eval_num_ast(node.args[0], env)))
    raise ValueError("unsupported numeric AST construct")


def _split_top_level_eq(latex):
    """Split 'LHS = RHS' if there is exactly one top-level '='."""
    if "=" not in latex:
        return None
    parts = [p.strip() for p in latex.split("=")]
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None
    # Ignore <=, >=, !=, ==
    if re.search(r"(?:\\le|\\ge|\\ne|<|>|!|==)$", parts[0]) or parts[1].startswith("="):
        return None
    return parts[0], parts[1]


def check_formula_dimensions(formulas, var_table):
    """Run honest SI dimensional analysis on algebraic equations."""
    var_dims = {}
    var_units = {}
    for row in var_table:
        sym = row["symbol"]
        u = row.get("unit")
        var_units[sym] = u
        var_dims[sym] = parse_unit_dimension(u) if u else None
    checks = []
    for f in formulas:
        fid = f["formula_id"]
        eq = _split_top_level_eq(f.get("latex", ""))
        if not eq:
            checks.append({"formula_id": fid, "status": "unable_to_determine", "reason": "not a single equality LHS=RHS"})
            continue
        lhs_py = _latex_to_python_expr(eq[0])
        rhs_py = _latex_to_python_expr(eq[1])
        if not lhs_py or not rhs_py:
            checks.append({"formula_id": fid, "status": "unable_to_determine", "reason": "contains calculus/matrix/unsupported syntax"})
            continue
        try:
            ltree = ast.parse(lhs_py, mode="eval").body
            rtree = ast.parse(rhs_py, mode="eval").body
        except Exception:
            checks.append({"formula_id": fid, "status": "unable_to_determine", "reason": "expression not algebraically parseable"})
            continue
        # Check for missing units on variables actually used in AST
        used_vars = {n.id for t in (ltree, rtree) for n in ast.walk(t) if isinstance(n, ast.Name) and n.id not in ("pi", "e", "sqrt", "abs", "sin", "cos", "tan", "exp", "log", "ln")}
        missing_u = sorted(v for v in used_vars if var_dims.get(v) is None)
        if missing_u:
            checks.append({
                "formula_id": fid,
                "status": "unable_to_determine",
                "reason": "missing or unrecognized units",
                "missing_units_for": missing_u,
            })
            continue
        try:
            dl, _ = _eval_dim_ast(ltree, var_dims)
            dr, _ = _eval_dim_ast(rtree, var_dims)
            if dl == dr:
                checks.append({
                    "formula_id": fid,
                    "status": "consistent",
                    "lhs_dimension": _dim_fmt(dl),
                    "rhs_dimension": _dim_fmt(dr),
                })
            else:
                checks.append({
                    "formula_id": fid,
                    "status": "dimensional_mismatch",
                    "lhs_dimension": _dim_fmt(dl),
                    "rhs_dimension": _dim_fmt(dr),
                })
        except Exception as exc:
            checks.append({"formula_id": fid, "status": "dimensional_mismatch" if "mismatch" in str(exc) else "unable_to_determine", "reason": str(exc)})
    return checks


def extract_numeric_assignments(prose_records, known_symbols=None):
    """Extract explicit numeric assignments like 'm = 2.0 kg' or 'where c is a constant with value 3.0'."""
    known_symbols = set(known_symbols or ())
    non_sym_nouns = STOPWORDS | {
        "constant", "parameter", "variable", "coefficient", "quantity",
        "factor", "term", "result", "output", "input", "score", "rate", "ratio",
    }
    assignments = {}
    for source_id, locator, raw_line in prose_records:
        cleaned = _normalize_prose_for_defs(raw_line)
        pats = [
            r"\b([A-Za-z][A-Za-z0-9_]*)\s*=\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(?:\s*(" + _EXPLICIT_UNIT_TOKENS + r"(?:/[A-Za-z0-9^]+)?))?",
            r"(?i)\b(?:where|with|here|let)\s+([A-Za-z][A-Za-z0-9_]*)\s+(?:is|denotes|represents|be)\s+[^.;。\n]{0,80}?\bwith\s+value\s+(?:of\s+)?([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(?:\s*(" + _EXPLICIT_UNIT_TOKENS + r"(?:/[A-Za-z0-9^]+)?))?",
            r"\b([A-Za-z][A-Za-z0-9_]*)\s+(?:has\s+|with\s+)?value\s+(?:of\s+)?([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(?:\s*(" + _EXPLICIT_UNIT_TOKENS + r"(?:/[A-Za-z0-9^]+)?))?",
            r"([A-Za-z][A-Za-z0-9_]*)\s*(?:取值为|值为|等于)\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
        ]
        for p_idx, pat in enumerate(pats):
            for m in re.finditer(pat, cleaned):
                sym = m.group(1)
                if sym.lower() in non_sym_nouns:
                    continue
                if p_idx == 2 and len(sym) > 1 and sym not in known_symbols:
                    continue
                val = float(m.group(2))
                unit = m.group(3) if m.lastindex and m.lastindex >= 3 else None
                rec = {"value": val, "unit": unit, "source_id": source_id, "locator": locator}
                lst = assignments.setdefault(sym, [])
                if not any(x["value"] == val and x["locator"] == locator for x in lst):
                    lst.append(rec)
    return assignments


def check_formula_numerics(formulas, assignments):
    """Verify computable equations when unambiguous numeric assignments exist."""
    checks = []
    # Flag conflicting assignments first
    unambiguous = {}
    for sym, recs in sorted(assignments.items()):
        vals = sorted({r["value"] for r in recs})
        if len(vals) > 1:
            checks.append({
                "kind": "assignment_conflict",
                "symbol": sym,
                "values": vals,
                "sources": [{"source_id": r["source_id"], "locator": r["locator"], "value": r["value"]} for r in recs],
                "status": "conflicting_assignments",
            })
        elif len(vals) == 1:
            unambiguous[sym] = vals[0]
    for f in formulas:
        fid = f["formula_id"]
        eq = _split_top_level_eq(f.get("latex", ""))
        if not eq:
            continue
        rhs_py = _latex_to_python_expr(eq[1])
        lhs_py = _latex_to_python_expr(eq[0])
        if not rhs_py or not lhs_py:
            continue
        try:
            rtree = ast.parse(rhs_py, mode="eval").body
            ltree = ast.parse(lhs_py, mode="eval").body
        except Exception:
            continue
        rhs_vars = sorted({n.id for n in ast.walk(rtree) if isinstance(n, ast.Name) and n.id not in ("pi", "e", "sqrt", "abs", "sin", "cos", "tan", "exp", "log", "ln")})
        missing_rhs = [v for v in rhs_vars if v not in unambiguous]
        if missing_rhs:
            checks.append({
                "kind": "formula_substitution",
                "formula_id": fid,
                "status": "insufficient_evidence",
                "assigned_inputs": {v: unambiguous[v] for v in rhs_vars if v in unambiguous},
                "missing_values_for": missing_rhs,
            })
            continue
        try:
            rhs_val = _eval_num_ast(rtree, unambiguous)
        except Exception as exc:
            checks.append({"kind": "formula_substitution", "formula_id": fid, "status": "evaluation_error", "error": str(exc)})
            continue
        lhs_vars = sorted({n.id for n in ast.walk(ltree) if isinstance(n, ast.Name) and n.id not in ("pi", "e", "sqrt", "abs", "sin", "cos", "tan", "exp", "log", "ln")})
        if lhs_vars and all(v in unambiguous for v in lhs_vars):
            lhs_val = _eval_num_ast(ltree, unambiguous)
            abs_diff = abs(lhs_val - rhs_val)
            denom = max(abs(lhs_val), abs(rhs_val), 1e-12)
            rel_err = abs_diff / denom
            if rel_err <= 1e-4 or abs_diff <= 1e-9:
                status = "verified"
            elif abs(lhs_val + rhs_val) / denom <= 1e-4:
                status = "sign_error_mismatch"
            else:
                status = "numeric_mismatch"
            checks.append({
                "kind": "formula_substitution",
                "formula_id": fid,
                "substituted_values": {v: unambiguous[v] for v in sorted(set(rhs_vars) | set(lhs_vars))},
                "computed_rhs": rhs_val,
                "stated_lhs": lhs_val,
                "abs_diff": abs_diff,
                "relative_error": rel_err,
                "status": status,
            })
        else:
            checks.append({
                "kind": "formula_substitution",
                "formula_id": fid,
                "substituted_values": {v: unambiguous[v] for v in rhs_vars},
                "computed_rhs": rhs_val,
                "status": "rhs_evaluated_lhs_unassigned",
            })
    return checks


def extract_derivation_and_conditions(prose_records):
    """Extract explicit derivation transitions, equation refs, assumptions, and boundary conditions."""
    steps = []
    assumptions = []
    boundary_conditions = []
    step_re = re.compile(
        r"(?i)(?:substitut(?:e|ing)|rearrang(?:e|ing)|combin(?:e|ing)|differentiat(?:e|ing)|integrat(?:e|ing)|"
        r"from\s+eq(?:uation)?\.?\s*\(?\w+\)?|therefore|hence|thus|it follows|"
        r"代入|整理得|联立|求导|积分|由式|由公式|由此可得)"
    )
    eq_ref_re = re.compile(r"(?i)(?:Eqs?\.?|Equation)\s*\(?([A-Za-z0-9.-]+)\)?|\((E\d+)\)|(?:式|公式)\s*[（(]?([A-Za-z0-9.-]+)[）)]?")
    assum_re = re.compile(r"(?i)(?:assum(?:e|ing)|under\s+the\s+assumption|neglect(?:ing)?|approximat(?:e|ion|ing)|<<|>>|假设|假定|近似|忽略|当[^，。]{1,20}远[大小]于)")
    bc_re = re.compile(r"(?i)(?:boundary\s+condition|initial\s+condition|at\s+[tx]\s*=\s*0|边界条件|初始条件)")

    for source_id, locator, line in prose_records:
        s = line.strip()
        if not s:
            continue
        refs = [next(g for g in m.groups() if g) for m in eq_ref_re.finditer(s)]
        if step_re.search(s):
            steps.append({
                "step_index": len(steps) + 1,
                "description": s[:240],
                "referenced_equations": list(dict.fromkeys(refs)),
                "source_id": source_id,
                "locator": locator,
            })
        if assum_re.search(s):
            assumptions.append({"statement": s[:240], "source_id": source_id, "locator": locator})
        if bc_re.search(s):
            boundary_conditions.append({"condition": s[:240], "source_id": source_id, "locator": locator})
    return steps, assumptions, boundary_conditions


def extract_metrics_and_conditions(prose_records, case):
    """Extract explicitly reported metrics, sample sizes, and thresholds/conditions."""
    items = []
    seen = set()
    metric_re = re.compile(
        r"(?i)\b(accuracy|precision|recall|f1(?:-score)?|auc|roc-auc|rmse|mae|r\^?2|p-value|p\s*[<>=≤≥]\s*0\.\d+|"
        r"sample\s+size|n\s*=\s*\d+|threshold|cutoff|confidence\s+interval|ci)\b"
        r"(?:\s*(?:=|:|is|of|was|were)\s*([-+]?\d+(?:\.\d+)?%?(?:\s*\[[^\]]+\])?))?"
    )
    zh_re = re.compile(r"(准确率|精确率|召回率|样本量|样本数|阈值|置信区间|显著性|p值)\s*(?:为|是|=|:|：)?\s*([-+]?\d+(?:\.\d+)?%?)?")
    cond_re = re.compile(r"(?i)\b(?:condition|criteria|inclusion|exclusion|under|subject to|筛选条件|纳入条件|排除标准|前提条件)\b")

    for source_id, locator, line in prose_records:
        s = line.strip()
        if not s:
            continue
        for m in metric_re.finditer(s):
            key = m.group(1).strip()
            val = m.group(2).strip() if m.group(2) else None
            sig = (source_id, locator, key.lower(), val)
            if sig not in seen:
                seen.add(sig)
                items.append({"kind": "metric", "name": key, "value": val, "quote": s[:200], "source_id": source_id, "locator": locator})
        for m in zh_re.finditer(s):
            key = m.group(1).strip()
            val = m.group(2).strip() if m.group(2) else None
            sig = (source_id, locator, key, val)
            if sig not in seen:
                seen.add(sig)
                items.append({"kind": "metric", "name": key, "value": val, "quote": s[:200], "source_id": source_id, "locator": locator})
        if cond_re.search(s):
            sig = (source_id, locator, "condition", s[:80])
            if sig not in seen:
                seen.add(sig)
                items.append({"kind": "condition", "name": "stated_condition", "value": s[:200], "quote": s[:200], "source_id": source_id, "locator": locator})
    if isinstance(case, dict):
        for k, v in case.items():
            if re.search(r"(?i)metric|condition|threshold|sample|n_samples", str(k)) and v is not None:
                items.append({"kind": "case_field", "name": str(k), "value": v, "quote": f"{k}={v}"[:200], "source_id": "case.json", "locator": f"case.{k}"})
    return items


def _dedupe_formulas(formulas):
    """Merge identical formulas across publisher-source.xml and source-formulas.xml."""
    by_key = {}
    ordered = []
    for f in formulas:
        norm = re.sub(r"\s+", "", f.get("latex", ""))
        fid = f.get("formula_id", "")
        src_id = f.get("source", {}).get("source_id", "")
        key = (norm, fid if not fid.startswith("formula-") else "")
        # Prefer merging across artifacts/publisher-source.xml and artifacts/source-formulas.xml
        matched = by_key.get((norm,))
        if matched is not None and (
            ("source-formulas.xml" in src_id and "publisher-source.xml" in matched["source"]["source_id"])
            or ("publisher-source.xml" in src_id and "source-formulas.xml" in matched["source"]["source_id"])
            or matched["source"]["source_id"] == src_id
        ):
            also = matched["source"].setdefault("also_in", [])
            alt = {"source_id": src_id, "locator": f["source"]["locator"], "formula_id": fid}
            if alt not in also:
                also.append(alt)
            # Prefer specific XML ID over auto-generated formula-#
            if matched["formula_id"].startswith("formula-") and not fid.startswith("formula-"):
                matched["formula_id"] = fid
            continue
        by_key[(norm,)] = f
        ordered.append(f)
    return ordered


def build_formula_result(case, task_md, input_dir):
    input_dir = Path(input_dir)
    formulas = []
    sources = []
    prose_records = []
    xml_defs = []
    pdf_files = []

    for p in sorted(input_dir.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix.lower() == ".pdf":
            pdf_files.append(p.relative_to(input_dir).as_posix())

    for p in collect_files(input_dir):
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        except Exception:
            continue
        rel = p.relative_to(input_dir).as_posix()
        if not text.strip():
            continue
        sources.append({"source_id": rel, "kind": p.suffix.lower().lstrip(".")})
        if p.suffix.lower() in (".xml", ".xhtml", ".html"):
            parsed_xml = parse_xml_document(text, rel)
            if parsed_xml is not None:
                f_list, x_defs, x_prose = parsed_xml
                formulas.extend(f_list)
                xml_defs.extend(x_defs)
                prose_records.extend(x_prose)
                if not f_list:
                    formulas.extend(parse_mathml(text, rel))
                continue
        formulas.extend(parse_mathml(text, rel))
        for idx, line in enumerate(text.splitlines(), 1):
            if line.strip():
                prose_records.append((rel, f"line {idx}", line))

    if task_md:
        for idx, line in enumerate(task_md.splitlines(), 1):
            if line.strip():
                prose_records.append(("task.md", f"line {idx}", line))

    # Case-provided formula text (if any), without inventing formulas.
    def walk(obj, loc):
        if isinstance(obj, dict):
            for k, v in obj.items():
                yield from walk(v, f"{loc}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                yield from walk(v, f"{loc}[{i}]")
        elif isinstance(obj, str):
            if "=" in obj and ("\\" in obj or "∑" in obj or "∫" in obj or len(obj) > 8):
                yield loc, obj

    if isinstance(case, dict):
        for loc, expr in walk(case, "case"):
            if re.search(r"(?i)formula|equation|expr|公式|方程", loc):
                formulas.append({
                    "formula_id": f"formula-{len(formulas)+1}",
                    "latex": expr.strip(),
                    "source": {"source_id": "case.json", "locator": loc},
                    "variables": sorted(_symbols_from_latex(expr)),
                })

    formulas = _dedupe_formulas(formulas)
    definitions = extract_definitions(prose_records)
    for xd in xml_defs:
        sym = _normalize_symbol_token(xd["symbol"])
        entry = definitions.setdefault(sym, {
            "definitions": [],
            "definition_status": "defined_in_text",
            "first_defined_at": {"source_id": xd["source_id"], "locator": xd["locator"]},
            "quotes": [],
        })
        if xd["definition"] not in entry["definitions"]:
            entry["definitions"].append(xd["definition"])
        if xd["quote"] not in entry["quotes"]:
            entry["quotes"].append(xd["quote"])

    # Re-run symbol extraction knowing any multi-letter defined symbols in prose
    known_multi = {s for s in definitions if len(s) > 1 and s.isalpha()}
    for f in formulas:
        f["variables"] = sorted(_symbols_from_latex(f.get("latex", ""), known_multi=known_multi))

    # Populate variable table, matching subscripted symbols against base definitions conservatively
    all_formula_vars = set()
    for f in formulas:
        all_formula_vars.update(f.get("variables", []))

    for sym in sorted(all_formula_vars):
        if sym in definitions:
            continue
        m_sub = re.match(r"^([A-Za-z]+)_\{?([A-Za-z0-9]+)\}?$", sym)
        if m_sub and m_sub.group(1) in definitions:
            base = m_sub.group(1)
            base_entry = definitions[base]
            definitions[sym] = {
                "definitions": [f"[inferred from base symbol {base}] {base_entry['definitions'][0]}"],
                "definition_status": "context_inferred",
                "first_defined_at": base_entry["first_defined_at"],
                "quotes": base_entry["quotes"],
            }
        else:
            definitions[sym] = {
                "definitions": [],
                "definition_status": "not_defined_in_material",
                "first_defined_at": None,
                "quotes": [],
            }

    joined_prose = "\n".join(line for _, _, line in prose_records)
    var_table = []
    for sym in sorted(definitions):
        entry = definitions[sym]
        defn = entry["definitions"][0] if entry["definitions"] else None
        unit, unit_status = extract_unit_from_def(defn)
        vrange, range_status = extract_range_from_text(sym, joined_prose)
        loc = entry.get("first_defined_at")
        var_table.append({
            "symbol": sym,
            "definition": defn,
            "definition_status": entry["definition_status"],
            "unit": unit,
            "unit_status": unit_status,
            "value_range": vrange,
            "range_status": range_status,
            "source": f"{loc['source_id']} ({loc['locator']})" if loc else "none",
            "first_defined_at": loc,
        })

    undefined = [v for v in var_table if v["definition_status"] == "not_defined_in_material"]
    inferred_vars = [v for v in var_table if v["definition_status"] == "context_inferred"]

    checks = []
    for f in formulas:
        missing = [
            s for s in f.get("variables", [])
            if definitions.get(s, {}).get("definition_status") == "not_defined_in_material"
        ]
        checks.append({
            "formula_id": f["formula_id"],
            "n_variables": len(f.get("variables", [])),
            "variables_without_prose_definition": missing,
            "status": "partial" if missing else "covered",
        })

    assignments = extract_numeric_assignments(prose_records, known_symbols=all_formula_vars | set(definitions))
    numeric = check_formula_numerics(formulas, assignments)
    dimensional = check_formula_dimensions(formulas, var_table)
    derivation_steps, extracted_assumptions, boundary_conditions = extract_derivation_and_conditions(prose_records)
    metrics_and_conditions = extract_metrics_and_conditions(prose_records, case)

    has_dim_error = any(d.get("status") == "dimensional_mismatch" for d in dimensional)
    has_num_error = any(n.get("status") in ("numeric_mismatch", "sign_error_mismatch", "conflicting_assignments") for n in numeric)

    if formulas:
        if undefined or inferred_vars or has_dim_error or has_num_error:
            status = "partial"
        else:
            status = "success"
    elif metrics_and_conditions:
        status = "partial"
    else:
        status = "unable_to_determine"

    limitations = []
    missing_info = []
    if not formulas:
        missing_info.append("formula_representation")
        limitations.append("未在材料中找到可解析的公式（MathML 或显式 LaTeX）；不得据此反推公式或把未知填0。")
    if pdf_files and not sources:
        missing_info.append("pdf_requires_text_extraction")
        limitations.append(f"输入包含未提取文本的 PDF（{', '.join(pdf_files)}）；需先用 pdf-text-tool 提取文本。")
    if undefined:
        missing_info.extend(f"definitions:{v['symbol']}" for v in undefined[:20])
        limitations.append("部分符号缺原文定义，变量表只能标记为 not_defined_in_material，不能按常识补写。")
    if formulas and not derivation_steps:
        missing_info.append("explicit_derivation_steps")
    if has_dim_error:
        limitations.append("量纲一致性核验发现左右两边量纲不匹配。")
    if has_num_error:
        limitations.append("数值核验发现赋值冲突或代入计算不匹配。")

    assumptions_out = ["公式仅来自输入材料中实际解析出的 MathML/LaTeX；未提供的内容不重建，未知值不填0。"]
    for a in extracted_assumptions:
        assumptions_out.append(f"{a['statement']} [{a['source_id']} {a['locator']}]")

    return {
        "status": status,
        "formulas": formulas,
        "variable_table": var_table,
        "symbol_checks": checks,
        "dimensional_checks": dimensional,
        "numeric_checks": numeric,
        "explicit_numeric_assignments": {k: sorted({r["value"] for r in v}) for k, v in assignments.items()},
        "derivation_steps": derivation_steps,
        "boundary_conditions": boundary_conditions,
        "explicit_metrics_and_conditions": metrics_and_conditions,
        "undefined_symbols": undefined,
        "inferred_symbols": inferred_vars,
        "missing_information": missing_info,
        "sources": sources,
        "assumptions": assumptions_out,
        "limitations": limitations,
    }
