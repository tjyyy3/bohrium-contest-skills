"""Loss-intolerant parsing for the documented G02 relation subset."""
import re
from html import escape

DIRECTIONS = {
    "forward": "forward directed true 正向 单向 -> --> → 指向 促进 激活 作用于 生成 activation activates",
    "backward": "reverse backward 反向 <- <-- ← 来源于",
    "both": "both bidirectional two-way 双向 互逆 <-> <--> ↔ ⇄ ⇌",
    "none": "none undirected false 无向 无方向 -- --- — —— –",
    "inhibit": "inhibit inhibits inhibition 抑制 -| --| ⊣",
    "reverse_inhibit": "|- |-- ⊢ reverse_inhibit",
}
SYMBOL = dict(forward="→", backward="←", both="↔", none="—", inhibit="⊣", reverse_inhibit="⊢")
TOKEN = re.compile(r"<--?>|--?>|<--?|--?\||\|--?|---?|——?|[–→←↔⇄⇌⊣⊢]|(?<=\s)-(?=\s)|指向|作用于|促进|激活|生成|抑制|来源于")
SOURCES = "from source src tail 起点 源 开始 subject"
TARGETS = "to target dst head 终点 目标 结束 object"


def key(name):
    return re.sub(r"[\s_-]", "", name).lower() if re.search(r"\w", name) else name


KINDS = {key(token): kind for kind, words in DIRECTIONS.items() for token in words.split()}
KINDS["-"] = "none"


def pick(obj, names, default=None):
    keys = {key(n) for n in names.split()}
    values = [v for k, v in obj.items() if key(k) in keys]
    if not values:
        return default
    if any(v != values[0] or type(v) != type(values[0]) for v in values[1:]):
        raise ValueError(f"conflicting fields {names}")
    return values[0]


def scalar(v, empty=False):
    if type(v) not in (str, int) or (not str(v).strip() and not (empty and v == "")):
        raise ValueError(f"expected nonblank text or ID, got {v!r}")
    if re.search(r"[\x00-\x09\x0b-\x1f]", str(v)):
        raise ValueError("control character in text")
    return str(v)


def parse_edge_string(text, known=()):
    s = text.strip()
    label = ""
    # A separated trailing annotation belongs to the edge unless the complete
    # destination is itself declared. Keep chemical names such as ATP(aq).
    match = re.search(r"\s+(?:\((.*)\)|（(.*)）)$", s)
    first = TOKEN.search(s)
    if match and first and s[first.end():].strip() not in known:
        label = match[1] or match[2] or ""
        s = s[:match.start()].rstrip()
    passive = re.fullmatch(r"(.+?)\s*由\s*(.+?)\s*(生成|激活|抑制|促进)", s)
    if passive:
        b, a, verb = passive.groups()
        if TOKEN.search(a) or TOKEN.search(b):
            raise ValueError("ambiguous passive relation")
        return a.strip(), b.strip(), KINDS[verb], label or verb
    tokens = list(TOKEN.finditer(s))
    if len(tokens) != 1:
        raise ValueError(f"expected one relation in {text!r}, use structured endpoints")
    t = tokens[0]
    a, b = s[:t.start()].strip(), s[t.end():].strip()
    if not a or not b or a.endswith(("<", "|")) or b.startswith((">", "|")):
        raise ValueError(f"invalid endpoints in {text!r}")
    verb = t.group()
    return a, b, KINDS[verb], label or (verb if verb.isalpha() else "")


def direction(item):
    by_kind = []
    for field in ("direction dir 方向", "arrow arrows", "directed"):
        val = pick(item, field, "")
        if val == "":
            if any(key(k) in map(key, field.split()) for k in item):
                raise ValueError("empty direction")
            continue
        if not isinstance(val, (str, bool)):
            raise ValueError("expected direction string or boolean")
        kind = KINDS.get(key(str(val).strip()))
        if not kind:
            raise ValueError(f"unknown direction {val!r}")
        if field == "directed" and kind == "forward":
            if "none" in by_kind:
                raise ValueError("conflicting directed flag")
            continue
        by_kind.append(kind)
    for field, kind in (("bidirectional", "both"), ("inhibitory", "inhibit")):
        flag = pick(item, field, False)
        if type(flag) is not bool:
            raise ValueError(f"expected boolean {field}")
        if flag:
            by_kind.append(kind)
    # Semantic inhibition and direction can be given separately.
    for field in ("type", "relation 关系", "meaning 含义", "label"):
        val = pick(item, field, "")
        semantic = KINDS.get(key(val.strip())) if isinstance(val, str) else None
        if semantic in ("inhibit", "reverse_inhibit", "both", "none") and (field != "label" or not by_kind):
            by_kind.append(semantic)
    kinds = set(by_kind)
    if kinds == {"forward", "inhibit"}:
        return "inhibit"
    if kinds == {"backward", "inhibit"}:
        return "reverse_inhibit"
    if len(kinds) > 1:
        raise ValueError(f"conflicting directions {by_kind}")
    return next(iter(kinds), "forward")


def expand_edges(raw):
    if isinstance(raw, list):
        return raw
    if not isinstance(raw, dict):
        raise ValueError("expected edge array or adjacency mapping")
    if pick(raw, SOURCES) is not None and pick(raw, TARGETS) is not None:
        return [raw]
    result = []
    for src, values in raw.items():
        for value in values if isinstance(values, list) else [values]:
            if isinstance(value, dict):
                if pick(value, SOURCES) is not None:
                    result.append(value)
                else:
                    result.append(dict(value, **{"from": src}))
            elif isinstance(value, str) and TOKEN.search(value):
                result.append(value)
            else:
                result.append({"from": src, "to": value})
    return result


def normalize_relations(obj):
    if isinstance(obj, list):
        obj = {"edges": obj}
    if not isinstance(obj, dict):
        raise ValueError("expected relation object or list")
    raw = pick(obj, "nodes objects entities items elements 节点", [])
    rows = expand_edges(pick(obj, "relations edges links connections pairs 关系 边 correct_relations"))
    if isinstance(raw, dict):
        expanded = []
        for name, value in raw.items():
            if isinstance(value, dict):
                if scalar(pick(value, "id key", name)) != name:
                    raise ValueError("conflicting mapped node ID")
                expanded.append({**value, "id": name})
            else:
                expanded.append({"id": name, "label": value})
        raw = expanded
    if not isinstance(raw, list):
        raise ValueError("expected node array or mapping")
    nodes, edges, ids, labels = [], [], set(), {}

    def add(nid, label):
        if nid in ids:
            raise ValueError(f"duplicate node ID {nid!r}")
        ids.add(nid)
        labels.setdefault(label, []).append(nid)
        nodes.append({"id": nid, "label": label})

    for n in raw:
        if isinstance(n, dict):
            nid = scalar(pick(n, "id key node_id", n.get("name", n.get("label", n.get("text")))))
            label = scalar(pick(n, "label", n.get("text", n.get("name", n.get("title", nid)))))
            add(nid, label)
        else:
            add(scalar(n), scalar(n))

    def endpoint(token):
        value = scalar(token)
        if value in ids:
            return value
        candidates = labels.get(value, [])
        if len(candidates) == 1:
            return candidates[0]
        if raw:
            raise ValueError(f"unknown or ambiguous endpoint {value!r}")
        add(value, value)
        return value

    for index, row in enumerate(rows, 1):
        try:
            if isinstance(row, list) and len(row) == 2:
                row = {"from": row[0], "to": row[1]}
            if isinstance(row, str):
                a, b, kind, label = parse_edge_string(row, ids | labels.keys())
                meta = {"source_text": row}
            elif isinstance(row, dict):
                a, b = pick(row, SOURCES), pick(row, TARGETS)
                if a is None or b is None:
                    raise ValueError("structured edge needs both endpoints")
                kind = direction(row)
                label = scalar(pick(row, "label 标签", next((row[k] for k in (
                    "meaning", "含义", "relation", "关系", "description", "说明", "type"
                ) if k in row), "")), empty=True)
                meta = {"raw": row}
            else:
                raise ValueError("invalid edge")
            edges.append({"from": endpoint(a), "to": endpoint(b), "direction": kind,
                          "label": label, **meta})
        except ValueError as exc:
            raise ValueError(f"edge {index}: {exc}") from exc
    if not nodes:
        raise ValueError("no nodes or relations")
    return nodes, edges


def baseline(nodes, edges):
    return {"n_nodes": len(nodes), "n_relations": len(edges),
            "n_both": sum(e["direction"] == "both" for e in edges)}


def relations_table(nodes, edges):
    def cell(s):
        return escape(s).replace("|", "&#124;").replace("\n", "<br>")
    labels = {n["id"]: n["label"] for n in nodes}
    lines = ["# Nodes", *[f"- {cell(i)} / {cell(s)}" for i, s in labels.items()],
             "", "| # | from ID / text | dir | to ID / text | label |", "|---|---|---|---|---|"]
    for i, e in enumerate(edges, 1):
        a, b = e["from"], e["to"]
        lines.append(f"| {i} | {cell(a)} / {cell(labels[a])} | {SYMBOL[e['direction']]} "
                     f"| {cell(b)} / {cell(labels[b])} | {cell(e['label'])} |")
    return "\n".join(lines) + "\n"
