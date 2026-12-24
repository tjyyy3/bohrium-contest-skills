"""MathML/text formula extraction with transparent variable and consistency checks.

Only MathML that is actually present is converted. Missing formulas, definitions,
or numeric data are reported as missing; they are never reconstructed.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon",
    "θ": "theta", "λ": "lambda", "μ": "mu", "π": "pi", "ρ": "rho", "σ": "sigma",
    "τ": "tau", "φ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
}
OPERATORS = {"×": r"\times", "·": r"\cdot", "÷": r"\div", "≤": r"\le", "≥": r"\ge",
             "≠": r"\ne", "±": r"\pm", "→": r"\to", "∑": r"\sum", "∫": r"\int",
             "∂": r"\partial", "∞": r"\infty", "−": "-", "–": "-"}


def _strip_ns(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _mtext(el, latex=True):
    """Convert a MathML element to a small, readable LaTeX string."""
    tag = _strip_ns(el.tag)
    if tag in ("math", "mrow", "mstyle", "mpadded", "semantics", "mphantom"):
        return "".join(_mtext(c) for c in el)
    if tag in ("mi", "mn", "mo", "mtext", "ms"):
        s = (el.text or "").strip()
        if tag == "mo" and s in OPERATORS:
            return OPERATORS[s]
        if s in GREEK:
            return "\\" + GREEK[s]
        if tag == "mi" and len(s) > 1 and s.isalpha():
            return "\\mathrm{" + s + "}"
        return s
    if tag == "mfrac":
        ch = list(el)
        if len(ch) >= 2:
            return r"\frac{" + _mtext(ch[0]) + "}{" + _mtext(ch[1]) + "}"
    if tag in ("msup", "msub", "msubsup"):
        ch = list(el)
        base = _mtext(ch[0]) if ch else ""
        if tag == "msup" and len(ch) >= 2:
            return base + "^{" + _mtext(ch[1]) + "}"
        if tag == "msub" and len(ch) >= 2:
            return base + "_{" + _mtext(ch[1]) + "}"
        if len(ch) >= 3:
            return base + "_{" + _mtext(ch[1]) + "}^{" + _mtext(ch[2]) + "}"
    if tag == "msqrt":
        return r"\sqrt{" + "".join(_mtext(c) for c in el) + "}"
    if tag == "mroot":
        ch = list(el)
        return r"\sqrt[" + (_mtext(ch[1]) if len(ch) > 1 else "") + "]{" + (_mtext(ch[0]) if ch else "") + "}"
    if tag == "mfenced":
        return r"\left(" + "".join(_mtext(c) for c in el) + r"\right)"
    if tag == "mtable":
        rows = [" & ".join(_mtext(c) for c in row) for row in el if _strip_ns(row.tag) == "mtr"]
        return r"\begin{matrix}" + r" \\ ".join(rows) + r"\end{matrix}"
    if tag in ("mspace",):
        return "\\,"
    if tag in ("munder", "mover", "munderover"):
        ch = list(el)
        base = _mtext(ch[0]) if ch else ""
        if len(ch) >= 2:
            return base + "_{" + _mtext(ch[1]) + "}" if tag == "munder" else base + "^{" + _mtext(ch[1]) + "}"
    return "".join(_mtext(c) for c in el)


def parse_mathml(text, path):
    """Return formula records from inline MathML or TeX-like text."""
    formulas = []
    root = None
    try:
        root = ET.fromstring(text)
    except Exception:
        root = None
    if root is not None:
        for el in root.iter():
            if _strip_ns(el.tag) in ("math",):
                latex = _mtext(el).strip()
                if latex:
                    formulas.append({"formula_id": el.attrib.get("id") or el.attrib.get("{http://www.w3.org/XML/1998/namespace}id") or f"formula-{len(formulas)+1}", "latex": latex, "source": {"source_id": path, "locator": "MathML"}, "variables": sorted(set(_symbols_from_latex(latex)))})
    if formulas:
        return formulas
    # Handle inline MathML embedded in Markdown/JSON/HTML text.
    for m in re.finditer(r"<(?:[A-Za-z0-9_]+:)?math\b.*?</(?:[A-Za-z0-9_]+:)?math>", text, flags=re.S | re.I):
        try:
            frag = ET.fromstring(m.group(0))
        except Exception:
            continue
        for el in frag.iter():
            if _strip_ns(el.tag) == "math":
                latex = _mtext(el).strip()
                if latex:
                    formulas.append({"formula_id": el.attrib.get("id") or f"formula-{len(formulas)+1}", "latex": latex, "source": {"source_id": path, "locator": f"char {m.start()}"}, "variables": sorted(set(_symbols_from_latex(latex)))})
    if formulas:
        return formulas
    # Text/LaTeX fallback: capture display math and numbered equations.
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
            formulas.append({"formula_id": f"formula-{len(formulas)+1}", "latex": expr, "source": {"source_id": path, "locator": f"line {i}"}, "variables": sorted(set(_symbols_from_latex(expr)))})
    return formulas


def _symbols_from_latex(expr):
    s = re.sub(r"\\(?:begin|end)\{[^}]*\}", " ", expr)
    s = re.sub(r"\\(?:frac|sqrt|mathrm|text|left|right|cdot|times|sum|int|partial|le|ge|ne|pm|to)\b", " ", s)
    s = re.sub(r"\\[A-Za-z]+", lambda m: m.group(0)[1:], s)
    # Greek commands and math italic identifiers. Ignore digits/operators.
    out = set()
    for tok in re.findall(r"[A-Za-z][A-Za-z0-9_]*", s):
        if tok in ("sin", "cos", "tan", "log", "ln", "exp", "max", "min", "lim", "det", "var", "cov"):
            out.add(tok)
        elif len(tok) <= 8:
            # Adjacent single-letter MathML identifiers (e.g. m c) are often
            # linearized as one token; keep each identifier reviewable.
            if tok.isalpha() and len(tok) > 1:
                out.update(tok)
            else:
                out.add(tok)
    return out


def collect_files(input_dir):
    input_dir = Path(input_dir)
    text_ext = {".xml", ".json", ".txt", ".md", ".tex", ".yaml", ".yml", ".csv", ".tsv"}
    for p in sorted(input_dir.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix.lower() in text_ext:
            if p.name in ("case.json", "task.json"):
                continue
            yield p


def extract_definitions(text):
    """Find explicit symbol definitions in prose; preserve the exact sentence."""
    defs = {}
    pats = [
        r"(?i)(?:where|with|here)\s+([A-Za-z\\][A-Za-z0-9_\\]*)\s+(?:is|denotes|represents|is defined as)\s+([^.;\n]{3,160})",
        r"([A-Za-z\\][A-Za-z0-9_\\]*)\s*(?:表示|为|是|定义为)\s*([^。；;\n]{2,120})",
        r"([A-Za-z\\][A-Za-z0-9_\\]*)\s*(?:is|denotes|represents)\s+([^.;\n]{3,160})",
    ]
    for pat in pats:
        for m in re.finditer(pat, text):
            sym, meaning = m.group(1), m.group(2).strip()
            if sym.lower() in ("and", "the", "where", "with", "for", "that", "this", "which", "it"):
                continue
            defs.setdefault(sym, []).append(meaning[:200])
    return {k: {"definitions": v, "definition_sources": "prose"} for k, v in defs.items()}


def build_formula_result(case, task_md, input_dir):
    input_dir = Path(input_dir)
    formulas = []
    sources = []
    all_text = []
    for p in collect_files(input_dir):
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        except Exception:
            continue
        rel = p.relative_to(input_dir).as_posix()
        if text.strip():
            sources.append({"source_id": rel, "kind": p.suffix.lower().lstrip(".")})
            all_text.append(text)
            formulas.extend(parse_mathml(text, rel))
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
                formulas.append({"formula_id": f"formula-{len(formulas)+1}", "latex": expr.strip(), "source": {"source_id": "case.json", "locator": loc}, "variables": sorted(set(_symbols_from_latex(expr)))})
    # Deduplicate by source + expression.
    seen = set()
    uniq = []
    for f in formulas:
        k = (f.get("source", {}).get("source_id"), f.get("latex"))
        if k not in seen:
            seen.add(k); uniq.append(f)
    formulas = uniq
    joined = "\n".join(all_text + ([task_md] if task_md else []))
    definitions = extract_definitions(joined)
    # Add variables from formulas into the variable table, marking absent definitions.
    var_table = []
    for f in formulas:
        for sym in f.get("variables", []):
            base = sym
            definitions.setdefault(base, {"definitions": [], "definition_sources": "none"})
    for sym in sorted(definitions):
        entry = definitions[sym]
        var_table.append({"symbol": sym, "definition": entry["definitions"][0] if entry["definitions"] else None,
                          "definition_status": "defined_in_text" if entry["definitions"] else "not_defined_in_material",
                          "unit": None, "unit_status": "not_stated", "source": entry.get("definition_sources")})
    # Explicit unit extraction near the variable's definition text.
    for row in var_table:
        if row["definition"]:
            m = re.search(r"([A-Za-zμµ°]+(?:\s*[·/]\s*[A-Za-z]+)?|\b(?:kg|g|mg|mL|L|mM|µM|uM|Pa|kPa|MPa|K|°C)\b)", row["definition"])
            if m:
                row["unit"] = m.group(1); row["unit_status"] = "text_candidate_needs_review"
    undefined = [v for v in var_table if v["definition_status"] != "defined_in_text"]
    # Symbol consistency across formula IDs: report symbols that appear in formulas but no prose definition.
    checks = []
    for f in formulas:
        missing = [s for s in f.get("variables", []) if not definitions.get(s, {}).get("definitions")]
        checks.append({"formula_id": f["formula_id"], "n_variables": len(f.get("variables", [])), "variables_without_prose_definition": missing, "status": "partial" if missing else "covered"})
    # Numeric verification: only attempt when explicit assignments are present; never invent values.
    numeric = []
    assignments = {}
    for m in re.finditer(r"([A-Za-z][A-Za-z0-9_]*)\s*=\s*([-+]?\d+(?:\.\d+)?)", joined):
        assignments.setdefault(m.group(1), []).append(float(m.group(2)))
    for a in assignments:
        if len(set(assignments[a])) > 1:
            numeric.append({"symbol": a, "values": sorted(set(assignments[a])), "status": "conflicting_assignments"})
    status = "success" if formulas and not undefined else ("partial" if formulas else "unable_to_determine")
    limitations = []
    if not formulas:
        limitations.append("未在材料中找到可解析的公式（MathML 或显式 LaTeX）；不得据此反推公式。")
    if undefined:
        limitations.append("部分符号缺原文定义，变量表只能标记为未定义，不能按常识补写。")
    return {
        "status": status,
        "formulas": formulas,
        "variable_table": var_table,
        "symbol_checks": checks,
        "numeric_checks": numeric,
        "explicit_numeric_assignments": {k: sorted(set(v)) for k, v in assignments.items()},
        "undefined_symbols": undefined,
        "missing_information": ([] if formulas else ["formula"]) + ([f"definitions:{v['symbol']}" for v in undefined[:20]]),
        "sources": sources,
        "assumptions": ["公式仅来自输入材料中实际解析出的 MathML/LaTeX；未提供的内容不重建。"],
        "limitations": limitations,
    }
