"""Offline index of citable material. Case metadata and instructions are kept separate."""
from collections import Counter, defaultdict
import copy
import hashlib
import html.entities
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from structure import compact, describe, fingerprint, local, text, model, GREEK

WRAPPERS = {"disp-formula", "inline-formula", "formula", "equation", "display-formula", "inline-equation"}
BLOCKS = {"title", "article-title", "p", "para", "simple-para", "paragraph", "tr", "row",
          "label", "statement", "list-item", "caption", "def", "term", "kwd", "abstract",
          "tex-math", "td", "th", "entry", "fn", "section-title", "subtitle", "note"}
IDS = ("source-id", "source_id", "sourceid", "original-id", "original_id", "rid", "id", "formula-id", "formula_id")
METRIC = re.compile(r"\d+(?:[.·]\d+)?\s*(?:%|‰|±|°|[A-Za-zμ]+)|[=<>≤≥±]|[0-9].{0,9}(?:次|例|组|人|个|项)|mean|median|metric|threshold|confidence|均值|偏差|误差|条件|样本|阈值", re.I)
DEFINE = re.compile(r"\b(where|denotes?|defined?|represents?|stands? for|assuming|provided|given|units?|let|respectively)\b|其中|单位|表示|定义|假设|记为|分别|令|取值|约束|范围", re.I)
FORMULA = re.compile(r"\$\$.+?\$\$|(?<!\\)\$[^$\n]+\$|\\\(.+?\\\)|\\\[.+?\\\]|\\begin\{(?:align|equation|math|gather)\*?\}.*?\\end\{(?:align|equation|math|gather)\*?\}", re.S)
TEXT = {".txt", ".md", ".rst", ".tex", ".csv", ".tsv", ".jsonl", ".html", ".htm", ".xhtml"}
MAX_BYTES = 32_000_000


def unique(seq):
    return list(dict.fromkeys(s for s in seq if s))


def no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field: " + key)
        result[key] = value
    return result


def reject_nonfinite(value):
    raise ValueError("non-finite JSON: " + value)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=no_duplicates,
                      parse_constant=reject_nonfinite)


def attrs(n):
    return {local(k).lower(): v for k, v in n.attrib.items()}


def ids(n):
    a = attrs(n)
    return unique(a.get(k, "").lstrip("#") for k in IDS)


def xml_root(data):
    # No DTD expansion, network, XInclude or stylesheet execution.
    xml = data.decode("utf-8-sig")
    if re.search(r"<!ENTITY\b|<!DOCTYPE[^>]*\[", xml, re.I):
        raise ValueError("DTD internal subset/entity declaration: inspect as text")
    try:
        return ET.fromstring(xml)
    except ET.ParseError as exc:
        if "undefined entity" not in str(exc):
            raise
    def resolve(m):
        if m[1] in {"amp", "lt", "gt", "quot", "apos"}:
            return m[0]
        value = html.entities.html5.get(m[1] + ";")
        if value is None:
            raise ValueError("unknown XML entity " + m[0])
        return "".join("&#" + str(ord(c)) + ";" for c in value)
    chunks = re.split(r"(<!\[CDATA\[.*?\]\]>|<!--.*?-->)", xml, flags=re.S)
    for i in range(0, len(chunks), 2):
        chunks[i] = re.sub(r"&([a-zA-Z][a-zA-Z0-9]+);", resolve, chunks[i])
    return ET.fromstring("".join(chunks))


class Index:
    def __init__(self):
        self.files = []
        self.sources = {}
        self.formulas = {}
        self.warnings = []
        self.by_id = defaultdict(list)
        self.by_shape = defaultdict(list)
        self.links = defaultdict(list)

    def source(self, name, at, s, kind, **info):
        if not s.strip():
            return None
        key = "S" + str(len(self.sources) + 1)
        hints = []
        if DEFINE.search(s):
            hints.append("definition?")
        if METRIC.search(s):
            hints.append("number/condition?")
        self.sources[key] = {"file": name, "at": at, "text": s, "kind": kind, "hints": hints, **info}
        return key

    def add_math(self, node, name, path, ancestors):
        wrapper = next((p for p in reversed(ancestors) if local(p.tag) in WRAPPERS), node)
        aux = next((p for p in reversed(ancestors) if ids(p) and local(p.tag) not in {"article", "sec", "body", "p"}), None)
        keys = unique(ids(wrapper) + ids(node) + (ids(aux) if aux is not None else []))
        label = next((text(c) for c in wrapper if local(c.tag) in {"label", "formula-label"}), wrapper.get("label", ""))
        shape = fingerprint(node)
        derived = Path(name).name == "source-formulas.xml"
        role = "catalog" if derived else ("publisher" if Path(name).name == "publisher-source.xml" else "material")
        loc = {"file": name, "at": path, "ids": keys, "label": label, "role": role}
        candidates = unique(x for key in keys for x in self.by_id.get(key, [])) if derived else []
        exact = self.by_shape.get(shape, []) if derived else []
        same = [x for x in candidates if x in exact]
        issues = []
        match = None
        if len(same) == 1:
            match = same[0]
            method = "id+tree"
        elif not candidates and len(exact) == 1:
            match = exact[0]
            method = "tree only: check IDs"
        elif candidates:
            issues.append("ID collision or tree conflict with " + ",".join(candidates))
            for x in candidates:
                self.formulas[x]["flags"].append("inspect catalog divergence: " + path)
        elif derived:
            issues.append("multiple trees match" if exact else "no identical publisher tree located")
        if match:
            origin = self.formulas[match]
            loc["match"] = method
            origin["copies"].append(loc)
            if label and origin["source"]["label"] and label != origin["source"]["label"]:
                origin["flags"].append("label conflict: " + label)
            if method != "id+tree":
                origin["flags"].append(method)
            if any(alt not in origin["alternatives"] for alt in describe(node)["alternatives"]):
                origin["flags"].append("different catalog annotation: inspect both files")
            return match
        key = "E" + str(len(self.formulas) + 1)
        record = describe(node)
        record["flags"].extend(issues)
        if wrapper is not node:
            for c in wrapper.iter():
                if local(c.tag) == "tex-math" and text(c):
                    record["alternatives"].append(text(c))
        display = local(wrapper.tag)
        if display == "math":
            display = node.get("display", "math")
        record.update(source=loc, copies=[], form=display, contexts=[], xref_from=[], shape=shape)
        isolated = copy.copy(node)
        isolated.tail = None
        record["mathml"] = ET.tostring(isolated, encoding="unicode")
        try:
            record["model"] = model(node)
        except ValueError as exc:
            record["manual_reason"] = str(exc)
        self.formulas[key] = record
        if role == "publisher":
            self.by_shape[shape].append(key)
            for i in keys:
                self.by_id[i].append(key)
        return key

    def xml(self, name, root):
        paths = {}
        mapped = {}
        blocks = []
        def walk(n, path, stack, inside=False):
            tag = local(n.tag)
            paths[n] = path
            if tag == "math":
                mapped[n] = self.add_math(n, name, path, stack)
                if not inside:
                    blocks.append(n)
                return
            use = (tag in BLOCKS or tag in WRAPPERS) and not inside
            # Keep rows together, but don't collapse an entire abstract / caption with many paragraphs.
            if tag in {"abstract", "caption", "list-item", "statement", "fn", "def"} and any(local(c.tag) in BLOCKS for c in n):
                use = False
            if use:
                blocks.append(n)
            count = Counter()
            for c in n:
                kind = local(c.tag)
                count[kind] += 1
                walk(c, path + "/" + kind + "[" + str(count[kind]) + "]", stack + (n,), inside or use)
            if not inside and not use and not len(n) and text(n):
                blocks.append(n)
        walk(root, "/" + local(root.tag) + "[1]", ())
        for b in blocks:
            refs = []
            eqs = []
            def visible(n):
                if n in mapped:
                    eq = mapped[n]
                    eqs.append(eq)
                    return " ⟦" + eq + " " + self.formulas[eq]["latex"] + "⟧ "
                tag = local(n.tag)
                if tag in {"xref", "cross-ref", "ref"}:
                    for attr in ("rid", "refid", "href", "target"):
                        refs.extend(a.lstrip("#") for a in attrs(n).get(attr, "").split())
                if tag in {"tex-math", "alt-text"}:
                    return " ⟨" + tag + " " + text(n) + "⟩ "
                buf = n.text or ""
                for c in n:
                    v = visible(c)
                    t = local(c.tag)
                    if t in {"sup", "sub"}:
                        v = ("^" if t == "sup" else "_") + "{" + v + "}"
                    if t in {"td", "th", "entry"}:
                        buf += (" | " if buf.strip() else "") + v
                    else:
                        buf += v
                    buf += c.tail or ""
                return buf
            s = compact(visible(b))
            key = self.source(name, paths[b], s, local(b.tag), ids=ids(b), equations=unique(eqs), references=unique(refs))
            if key:
                for eq in unique(eqs):
                    self.formulas[eq]["contexts"].append(key)
                for rid in unique(refs):
                    self.links[(name, rid)].append(key)

    def prose(self, name, s):
        if name.endswith(".json"):
            def visit(value, ptr):
                if isinstance(value, dict):
                    for k, v in value.items():
                        visit(v, ptr + "/" + k.replace("~", "~0").replace("/", "~1"))
                elif isinstance(value, list):
                    for j, v in enumerate(value):
                        visit(v, ptr + "/" + str(j))
                else:
                    self.source(name, "#" + ptr, str(value), "json")
            visit(json.loads(s, object_pairs_hook=no_duplicates, parse_constant=reject_nonfinite), "")
            return
        for i, line in enumerate(s.splitlines(), 1):
            self.source(name, "L" + str(i), line.strip(), "line")
        if len(s) < 2_000_000:
            for m in FORMULA.finditer(s):
                if "\n" in m[0]:
                    i = s.count("\n", 0, m.start()) + 1
                    self.source(name, "L%d-L%d" % (i, i + m[0].count("\n")), m[0], "multiline candidate")

    def scan(self, base):
        def order(f):
            return ({"publisher-source.xml": 0, "source-formulas.xml": 2}.get(f.name, 1), f.as_posix())
        for path in sorted(base.rglob("*"), key=order):
            name = path.relative_to(base).as_posix()
            if path.is_symlink() or not path.resolve().is_relative_to(base.resolve()):
                self.warnings.append("not read: link " + name)
                continue
            if not path.is_file():
                continue
            row = {"file": name}
            self.files.append(row)
            if name in {"case.json", "task.md"}:
                row["state"] = "instructions: read separately"
                continue
            before = (len(self.sources), len(self.formulas))
            try:
                row["bytes"] = path.stat().st_size
                ext = path.suffix.lower()
                if ext not in TEXT | {".xml", ".nxml", ".mml", ".mathml", ".json"} or row["bytes"] > MAX_BYTES:
                    row["state"] = "inspect separately: format or size"
                    self.warnings.append(row["state"] + " " + name)
                    continue
                data = path.read_bytes()
                row["sha256"] = hashlib.sha256(data).hexdigest()
                if ext in {".xml", ".nxml", ".mml", ".mathml"}:
                    self.xml(name, xml_root(data))
                else:
                    self.prose(name, data.decode("utf-8-sig"))
                row["state"] = "indexed"
            except (OSError, ValueError, ET.ParseError, RecursionError) as exc:
                row["state"] = "read error: " + str(exc)
                self.warnings.append(name + ": " + row["state"])
            row["passages"] = len(self.sources) - before[0]
            row["new_equations"] = len(self.formulas) - before[1]
        for eq in self.formulas.values():
            src = eq["source"]
            eq["xref_from"] = unique(x for k in src["ids"] for x in self.links.get((src["file"], k), []))
        for rec in self.sources.values():
            if rec["kind"] != "line" and rec["kind"] != "json" and rec["kind"] != "tex-math":
                continue
            if FORMULA.search(rec["text"][:10000]) or rec["kind"] == "tex-math":
                rec["hints"].append("formula candidate?")
        if not self.formulas:
            self.warnings.append("No indexed MathML. Check text, TeX, tables, images and unread files before deciding availability.")
        return dict(files=self.files, sources=self.sources, formulas=self.formulas, warnings=self.warnings)


def written_forms(symbol):
    raw = symbol
    for glyph, cmd in GREEK.items():
        raw = re.sub(r"\\" + cmd + r"(?![A-Za-z])", glyph, raw)
    forms = [symbol, raw]
    if "_{" in raw:
        short = raw.replace("_{", "_").replace("}", "").replace(" ", "")
        forms.extend([short, short.replace("-", "−")])
    return unique(forms)


def concordance(index, key):
    """Lexical candidates only. An occurrence is not a definition."""
    eqs = index["formulas"]
    passages = index["sources"]
    eq = eqs[key]
    primary = eq["source"]["file"]
    origins = [int(s[1:]) for s in eq["contexts"] if passages[s]["file"] == primary]
    anchor = origins[0] if origins else 1
    linked = unique(rid for s in eq["contexts"] + eq["xref_from"]
                  for rid in passages[s].get("references", []) if rid not in eq["source"]["ids"])
    related = [k for k, row in eqs.items() if k != key and row["source"]["file"] == primary and set(row["source"]["ids"]) & set(linked)]
    candidates = []
    for label, p in passages.items():
        if p["file"] != primary or p["kind"] in WRAPPERS | {"math", "tex-math"}:
            continue
        line = re.sub(r"⟦E[0-9]+ ", " ", p["text"]).replace("⟧", " ")
        distance = abs(int(label[1:]) - anchor)
        definition = "definition?" in p["hints"]
        if definition or distance <= 3:
            candidates.append((label, line, definition, distance))
    rows = []
    for symbol, roles in eq["symbols"].items():
        base = symbol.split("_{", 1)[0]
        def pattern(token):
            forms = written_forms(token)
            return re.compile(r"(?<![A-Za-z0-9_Α-ω\\])(?:" + "|".join(map(re.escape, forms)) + r")(?![A-Za-z0-9_Α-ω])")
        exact = pattern(symbol)
        loose = pattern(base) if base != symbol else None
        hits = []
        for s, line, definition, dist in candidates:
            kind = "exact" if exact.search(line) else ("base only" if loose and loose.search(line) else "")
            if kind:
                hits.append((kind != "exact", not definition, dist, int(s[1:]), s, kind))
        hits.sort()
        other = []
        variants = []
        for k, row in eqs.items():
            if k == key or row["source"]["file"] != primary:
                continue
            if symbol in row["symbols"]:
                other.append(k)
            for item in row["symbols"]:
                if item.split("_{", 1)[0] == base and item != symbol:
                    variants.append(item + "@" + k)
        rows.append({"symbol": symbol, "roles": roles, "passages": [(h[4], h[5]) for h in hits[:3]],
                     "same_written_form": other[:6], "variants": unique(variants)[:4]})
    return related, rows
