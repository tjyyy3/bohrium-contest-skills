"""Presentation MathML: structural records first, TeX as a review aid only."""
import hashlib
import json
import re


def local(name):
    return name.split("}")[-1].split(":")[-1]


def compact(s):
    return " ".join(s.split())


def text(node):
    return compact("".join(node.itertext()))


def children(node):
    return [c for c in node if local(c.tag) not in {"annotation", "annotation-xml"}]


def tree(node):
    """Keep tag boundaries, text, attributes and child order. Ignore prefix spelling and ids."""
    attrs = {local(k): v for k, v in node.attrib.items()
             if local(k) not in ("id", "alttext", "altimg", "href", "class")}
    items = [local(node.tag)]
    if attrs:
        items.append(dict(sorted(attrs.items())))
    if node.text and node.text.strip():
        items.append(node.text.strip())
    for c in children(node):
        items.append(tree(c))
        if c.tail and c.tail.strip():
            items.append(c.tail.strip())
    return items


def fingerprint(node):
    return hashlib.sha256(json.dumps(tree(node), ensure_ascii=False).encode()).hexdigest()

GREEK = dict(zip("αβγδεζηθικλμνξοπρςστυφχψωϕϵϑϖϱΓΔΘΛΞΠΣΥΦΨΩ",
                 "alpha beta gamma delta varepsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho varsigma sigma tau upsilon varphi chi psi omega phi epsilon vartheta varpi varrho Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega".split()))
OPS = {"−": "-", "·": r"\cdot", "⋅": r"\cdot", "×": r"\times", "÷": r"\div",
       "∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∞": r"\infty", "∂": r"\partial",
       "∇": r"\nabla", "→": r"\to", "↔": r"\leftrightarrow", "⇒": r"\Rightarrow",
       "≈": r"\approx", "≠": r"\ne", "≡": r"\equiv", "≤": r"\le", "≥": r"\ge",
       "±": r"\pm", "∓": r"\mp", "∈": r"\in", "∝": r"\propto", "∼": r"\sim",
       "…": r"\ldots", "⋯": r"\cdots", "′": r"\prime", "∧": r"\wedge", "∨": r"\vee",
       "⟨": r"\langle", "⟩": r"\rangle", "‖": r"\Vert",
       "\u2062": r"\,", "\u2061": "", "\u2063": ",", "\u00a0": " "}
ESC = {"\\": r"\backslash{}", "^": r"\hat{}", "~": r"\sim", **{s: "\\" + s for s in "{}#$%&_"}}
VARIANT = {"bold": "mathbf", "normal": "mathrm", "italic": "mathit", "double-struck": "mathbb",
           "script": "mathcal", "sans-serif": "mathsf", "fraktur": "mathfrak", "bold-italic": "boldsymbol"}
ARITY = {"mfrac": 2, "msub": 2, "msup": 2, "msubsup": 3, "mroot": 2, "mover": 2, "munder": 2, "munderover": 3}


def escaped(s):
    return "".join(ESC.get(c, c) for c in s)


def token(s):
    if s == "ο":
        return r"\mathrm{o}"
    if s in GREEK:
        return "\\" + GREEK[s]
    return OPS.get(s, escaped(s))


def brace(s):
    return "{" + s + "}"


def styled(s, variant, flags):
    if not variant:
        return s
    if variant in VARIANT:
        return "\\" + VARIANT[variant] + brace(s)
    flags.append("inspect mathvariant=" + variant)
    return s


def render(node, flags=None):
    if flags is None:
        flags = []
    tag = local(node.tag)
    kids = children(node)
    if tag in ("mi", "mn", "mo", "mtext", "ms"):
        s = text(node)
        if not s:
            flags.append("empty " + tag)
        if tag in ("mtext", "ms"):
            return r"\text" + brace(escaped(s))
        if tag == "mi" and re.search(r"[=+−*/<>-]", s):
            flags.append("operator inside an identifier")
        if tag == "mn":
            s = s.replace("−", "-")
        return styled(token(s), node.get("mathvariant"), flags)
    if tag == "mspace":
        return r"\,"
    if tag == "none":
        return ""
    if (node.text or "").strip() or any((c.tail or "").strip() for c in node):
        flags.append("direct text in " + tag)
    if tag in ARITY and len(kids) != ARITY[tag]:
        flags.append("wrong child count: " + tag)
        return r"\text{[incomplete " + escaped(tag) + "]}"
    parts = [render(c, flags) for c in kids]
    seq = " ".join(p for p in parts if p)
    if tag in ("math", "mrow", "semantics", "mstyle", "mtd"):
        if tag == "semantics" and len(parts) != 1:
            flags.append("ambiguous presentation child")
        if not seq and tag != "mtd":
            flags.append("empty " + tag)
        if tag == "mstyle" and node.get("mathvariant"):
            flags.append("inspect inherited mathvariant")
        return styled(seq, node.get("mathvariant"), flags)
    if tag == "mfrac":
        if node.get("bevelled") == "true" or "linethickness" in node.attrib:
            flags.append("check fraction bar / binomial")
        return r"\frac" + brace(parts[0]) + brace(parts[1])
    if tag in ("msub", "msup", "msubsup"):
        base = parts[0] if local(kids[0].tag) in ("mi", "mn", "mo") else brace(parts[0])
        if local(kids[0].tag) == "mn" and base.startswith(("-", "+")):
            flags.append("check signed script base")
            base = brace(base)
        if tag != "msup" and parts[1].strip().endswith(("+", "-", "=")):
            flags.append("inspect trailing index operator")
        sub = "_" + brace(parts[1]) if tag != "msup" else ""
        sup = "^" + brace(parts[-1]) if tag != "msub" else ""
        return base + sub + sup
    if tag == "msqrt":
        if not seq:
            flags.append("empty radical")
        return r"\sqrt" + brace(seq)
    if tag == "mroot":
        return r"\sqrt[" + parts[1] + "]" + brace(parts[0])
    if tag == "mfenced":
        sep = "".join(node.get("separators", ",").split())
        mid = "".join((token(sep[min(i - 1, len(sep) - 1)]) + " " if i and sep else "") + p
                      for i, p in enumerate(parts))
        return (token(node.get("open", "(")) + " " + mid + " " + token(node.get("close", ")"))).strip()
    if tag in ("mover", "munder", "munderover"):
        base = parts[0]
        if tag == "mover":
            accent = {"¯": "bar", "‾": "overline", "→": "vec", "^": "hat", "ˆ": "hat", "~": "tilde", "˙": "dot", "¨": "ddot"}.get(text(kids[1]))
            if accent:
                return "\\" + accent + brace(base)
        if base in (r"\sum", r"\prod", r"\int", "lim", r"\mathrm{lim}"):
            if "lim" in base:
                base = r"\lim"
            return base + ("_" + brace(parts[1]) if tag != "mover" else "") + ("^" + brace(parts[-1]) if tag != "munder" else "")
        if tag != "mover":
            base = r"\underset" + brace(parts[1]) + brace(base)
        if tag != "munder":
            base = r"\overset" + brace(parts[-1]) + brace(base)
        return base
    if tag == "mtable":
        return r"\begin{matrix} " + " \\\\ ".join(parts) + r" \end{matrix}"
    if tag == "mtr":
        return " & ".join(parts)
    flags.append("inspect raw " + tag)
    return r"\text{[" + escaped(tag) + "]} " + seq


def symbols(node):
    """Return exact written forms including indices, plus index variables for review."""
    out = {}
    def add(key, role):
        if key:
            out.setdefault(key, [])
            if role not in out[key]:
                out[key].append(role)
    def visit(n, role="identifier"):
        tag = local(n.tag)
        kids = children(n)
        if tag == "mi":
            add(render(n), role)
        elif tag in ("msub", "msubsup") and len(kids) >= 2 and local(kids[0].tag) == "mi":
            add(render(kids[0]) + "_" + brace(render(kids[1])), "indexed")
            visit(kids[1], "index")
            for k in kids[2:]:
                visit(k, "superscript")
        elif tag == "mover" and len(kids) == 2 and local(kids[0].tag) == "mi":
            add(render(n), "decorated")
        else:
            for i, k in enumerate(kids):
                visit(k, "superscript" if tag == "msup" and i == 1 else role)
    visit(node)
    return out


def describe(node):
    flags = []
    latex = render(node, flags)
    operators = [text(n) for n in node.iter() if local(n.tag) == "mo"]
    if sum(s in ("(", "[", "{") for s in operators) != sum(s in (")", "]", "}") for s in operators):
        flags.append("check unmatched fence or one-sided cases")
    refs = [text(c) for c in node.iter() if local(c.tag) == "annotation" and "tex" in c.get("encoding", "").lower()]
    if node.get("alttext"):
        refs.append(node.get("alttext"))
    return {"latex": latex, "symbols": symbols(node), "tree": tree(node),
            "flags": list(dict.fromkeys(flags)), "alternatives": refs}


def model(root):
    """Produce a restricted, reviewable expression for scalar substitution. No guessing."""
    aliases = {}
    reverse = {}
    ids = {}
    operators = {"+": "+", "-": "-", "−": "-", "⋅": "*", "·": "*", "×": "*", "*": "*", "\u2062": "*",
               "/": "/", "÷": "/", "(": "(", ")": ")", "=": "="}

    def index_ok(n):
        t = local(n.tag)
        if t in ("mi", "mtext"):
            return text(n).isalpha()
        if t == "mn":
            return text(n).isascii() and text(n).isdigit()
        if t == "mrow":
            cs = children(n)
            if len(cs) == 1:
                return index_ok(cs[0])
            return (len(cs) == 3 and local(cs[1].tag) == "mo" and text(cs[1]) in ("+", "-", "−")
                    and index_ok(cs[0]) and index_ok(cs[2]))
        return False

    def atom(n):
        t = local(n.tag)
        cs = children(n)
        if t == "mi":
            if len(text(n)) != 1 or not text(n).isalpha() or n.get("mathvariant") not in (None, "italic", "normal"):
                raise ValueError("verify identifier role or vector notation manually")
            return render(n)
        if t in ("msub", "msubsup") and len(cs) == ARITY[t] and local(cs[0].tag) == "mi" and index_ok(cs[1]):
            return atom(cs[0]) + "_" + brace(render(cs[1]))
        raise ValueError("check scalar symbol and index syntax")

    def quantity(n):
        key = atom(n)
        identity = tree(n) if local(n.tag) == "mi" else [tree(x) for x in children(n)[:2]]
        if key in ids and ids[key] != identity:
            raise ValueError("different symbol trees share a preview")
        if key not in reverse:
            code = "q" + str(len(reverse) + 1)
            reverse[key] = code
            aliases[code] = key
            ids[key] = identity
        return reverse[key]

    def convert(n):
        t = local(n.tag)
        cs = children(n)
        if t in ("mi", "msub"):
            return quantity(n)
        if t == "mn" and re.fullmatch(r"(?:\d+(?:\.\d*)?|\.\d+)", text(n), re.ASCII):
            return text(n)
        if t == "mo" and text(n) in operators:
            return operators[text(n)]
        if t in ("mrow", "semantics"):
            value = sequence(cs)
            return "(" + value + ")"
        if t == "mfenced" and len(cs) == 1 and n.get("open", "(") == "(" and n.get("close", ")") == ")":
            return "(" + convert(cs[0]) + ")"
        if t == "mfrac" and len(cs) == 2 and not any(k in n.attrib for k in ("linethickness", "bevelled")):
            return "((" + convert(cs[0]) + ")/(" + convert(cs[1]) + "))"
        if t in ("msup", "msubsup") and len(cs) == ARITY[t] and local(cs[-1].tag) == "mn" and re.fullmatch("[0-9]+", text(cs[-1])):
            base = quantity(n) if t == "msubsup" else convert(cs[0])
            return "((" + base + ")**" + text(cs[-1]) + ")"
        if t == "msqrt":
            return "sqrt(" + sequence(cs) + ")"
        raise ValueError("manual reading needed at " + t)

    def sequence(nodes):
        if not nodes:
            raise ValueError("empty expression")
        out = []
        operand = True
        level = 0
        for n in nodes:
            if len(nodes) > 1 and local(n.tag) in ("mrow", "semantics"):
                group = children(n)
                while len(group) == 1 and local(group[0].tag) in ("mrow", "semantics"):
                    group = children(group[0])
                if len(group) > 1:
                    raise ValueError("nested row without explicit scope: check grouping manually")
            val = convert(n)
            if val == "(":
                if not operand:
                    raise ValueError("function or implicit product")
                level += 1
            elif val == ")":
                level -= 1
                if level < 0 or operand:
                    raise ValueError("unbalanced fence")
            elif val in ("+", "-", "*", "/"):
                if operand and val not in ("+", "-"):
                    raise ValueError("operator without operand")
                operand = True
            else:
                if not operand or val == "=":
                    raise ValueError("adjacent tokens or nested equality: inspect manually")
                operand = False
            out.append(val)
        if operand or level:
            raise ValueError("incomplete expression")
        return " ".join(out)

    cs = children(root)
    while len(cs) == 1 and local(cs[0].tag) in ("mrow", "semantics"):
        cs = children(cs[0])
    if len(cs) < 3 or local(cs[1].tag) != "mo" or text(cs[1]) != "=":
        raise ValueError("not a simple scalar equality")
    if local(cs[0].tag) == "msubsup":
        raise ValueError("powered left-hand side")
    lhs = atom(cs[0])
    rhs = sequence(cs[2:])
    return {"lhs": lhs, "expr": rhs, "aliases": aliases}
