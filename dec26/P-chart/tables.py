"""Literal table reader. Expanded positions are 1-based, with explicit origins."""
import csv
from html.parser import HTMLParser
import io
import json
import re

ROW_KEYS = ("rows", "data", "body", "values", "cells", "matrix", "table_data", "records")
HEAD_KEYS = ("headers", "header", "columns", "column_names", "column_headers", "thead")
TEXT_KEYS = ("text", "content", "value", "literal", "label", "name", "html", "raw", "markdown")
PIPE = re.compile(r"(?<!\\)\|")
HTML = re.compile(r"<(?:\w+:)?table[\s>]", re.I)

def first(obj, keys):
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k] is not None and obj[k] != "":
                return obj[k]

def literal(x):
    if isinstance(x, str):
        return x
    return json.dumps(x, ensure_ascii=False)

def plain(x):
    if isinstance(x, dict):
        value = first(x, TEXT_KEYS)
        if value is not None:
            return literal(value)
    return literal(x)

def cell(x, attrs=None, th=False):
    props = attrs if attrs is not None else (x if isinstance(x, dict) else {})
    return (plain(x), props.get("rowspan", props.get("rowSpan", 1)),
            props.get("colspan", props.get("colSpan", 1)), th)

class Grid(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.tables = []
        self.part = ""
        self.item = self.row = None
        self.flags = []

    def handle_starttag(self, tag, attrs):
        tag = tag.split(":")[-1]
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.tables.append(([], [], []))
                self.part = ""
            else:
                self.flags.append("nested table: inspect literal")
            return
        if self.depth != 1:
            return
        if tag in ("thead", "tfoot", "tbody"):
            self.part = tag
        elif tag == "tr":
            self.row = []
            rows, heads, feet = self.tables[-1]
            rows.append(self.row)
            if self.part == "thead":
                heads.append(len(rows))
            if self.part == "tfoot":
                feet.append(len(rows))
            self.item = None
        elif tag in ("td", "th"):
            if self.row is None:
                self.flags.append("cell outside row")
                return
            self.item = ["", dict(attrs), tag == "th"]
            self.row.append(self.item)
        elif tag == "br" and self.item:
            self.item[0] += "\n"
        elif tag in ("sup","sub","math") and self.item:
            self.flags.append("inline scripts/math: check original typography")
    def handle_endtag(self, tag):
        tag = tag.split(":")[-1]
        if tag == "table":
            self.depth = max(0, self.depth - 1)
        if self.depth != 1:
            self.row = self.item = None
            return
        if tag in ("th", "td", "tr"):
            self.item = None
        if tag == "tr":
            self.row = None
        if tag in ("thead", "tfoot", "tbody"):
            self.part = ""
    def handle_data(self, data):
        if self.depth == 1 and self.item is not None:
            self.item[0] += data

def expand(rows, heads, feet, flags):
    positions, spans, grid, th_rows = {}, [], [], []
    for i, row in enumerate(rows, 1):
        if row and all(c[3] for c in row):
            th_rows.append(i)
        j = 1
        for s, r, c, _ in row:
            while (i, j) in positions:
                j += 1
            try:
                r, c = int(r), int(c)
            except (ValueError, TypeError):
                raise ValueError("unreadable span") from None
            if r < 1 or c < 1 or r+i-1 > len(rows) or c > 2048 or len(positions)+r*c > 300000:
                raise ValueError("invalid or oversized span/grid")
            if r*c > 1:
                spans.append({"row": i, "col": j, "rowspan": r, "colspan": c})
            for y in range(i, i+r):
                for x in range(j, j+c):
                    if (y, x) in positions:
                        raise ValueError("overlapping spans")
                    positions[y,x] = s
            j += c
    widths = [0]*len(rows)
    for y,x in positions:
        widths[y-1] = max(widths[y-1], x)
    for i,n in enumerate(widths,1):
        grid.append([positions.get((i,j),"") for j in range(1,n+1)])
    if not positions:
        raise ValueError("no cells")
    if len(set(widths)) != 1 or sum(widths) != len(positions):
        flags.append("ragged rows/gaps: check alignment before comparison")
    if not heads:
        flags.append("header boundary not declared")
    result = {"rows":grid, "header_rows":heads}
    if th_rows:
        result["all_th_rows"] = th_rows
    if spans:
        result["spans"] = spans
    if feet:
        result["footer_rows"] = feet
    return result

def objects(obj, flags):
    heads = first(obj, HEAD_KEYS)
    rows = first(obj, ROW_KEYS) if isinstance(obj,dict) else obj
    if not isinstance(rows,list) or not rows:
        raise ValueError("missing row array")
    if isinstance(heads,list) and heads and not isinstance(heads[0],list):
        heads = [heads]
    if not isinstance(heads,list):
        heads = []
    if all(isinstance(r,dict) and isinstance(r.get("cells"), list) for r in rows):
        rows = [r["cells"] for r in rows]
    if all(isinstance(r,dict) for r in rows):
        keys = list(dict.fromkeys(k for r in rows for k in r))
        order = [plain(v) for v in heads[0]] if len(heads)==1 else keys
        if set(order)!=set(keys) or len(order)!=len(keys) or len(heads)>1:
            raise ValueError("object keys disagree with supplied headers")
        if not heads:
            heads=[order]
            flags.append("column names taken from record keys")
        if any(len(r)!=len(order) for r in rows):
            flags.append("absent record fields left blank: inspect original")
        rows = [[r.get(k,"") for k in order] for r in rows]
    if not all(isinstance(r,list) for r in heads+rows):
        raise ValueError("mixed rows")
    if any(not isinstance(v,str) for r in heads+rows for v in r):
        flags.append("typed values: check original JSON for formatting and metadata")
    return [expand([[cell(v) for v in r] for r in heads+rows],
                   list(range(1,len(heads)+1)), [], flags)]

def pipes(line):
    s = line.strip()
    if s.startswith("|"):
        s=s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s=s[:-1]
    return [x.strip() for x in PIPE.split(s)]

def delimited(text, flags, delimiter):
    if delimiter=="|":
        lines=text.splitlines()
        hits=[i for i,line in enumerate(lines) if len(pipes(line))>1]
        if len(hits)<2:
            raise ValueError("no multi-row pipe body")
        if len(hits) < len([l for l in lines if l.strip()]):
            flags.append("non-grid lines retained in literal")
        if any(j!=i+1 for i,j in zip(hits,hits[1:])):
            raise ValueError("disconnected pipe blocks")
        rows=[pipes(lines[i]) for i in hits]
        rules=[i for i,r in enumerate(rows) if i and len(r)==len(rows[i-1])
               and all(re.fullmatch(r":?-+:?",s) for s in r)
               and any(":" in s or len(s)>=2 for s in r)]
        if len(rules)>1:
            raise ValueError("multiple header separators")
        heads=[]
        if rules:
            n=rules[0]
            heads=list(range(1,n+1))
            rows.pop(n)
    else:
        rows=list(csv.reader(io.StringIO(text), delimiter=delimiter, strict=True))
        heads=[]
        if len(rows)<2 or max(map(len,rows))<2:
            raise ValueError("too few delimited rows")
        if delimiter==",":
            looks_numeric=any(re.match(r"^\s*[<>≤≥~≈+−-]?\s*[.\d]",s) for r in rows[1:] for s in r)
            if len({len(row) for row in rows})>1 or not looks_numeric:
                raise ValueError("ambiguous CSV structure: check literal")
        flags.append("delimiter interpretation: verify against source")
    return [expand([[cell(v) for v in r] for r in rows], heads, [], flags)]

def decode(raw):
    """Keep the source even when the layout is ambiguous."""
    flags=[]
    fmt="unresolved"
    grids=[]
    try:
        if isinstance(raw,(dict,list)):
            key=first(raw,("table_html","table_markdown","html","markdown","raw_table","table","table_data","latex"))
            if isinstance(raw,dict) and not key and isinstance(raw.get("content"),(dict,list)):
                key=raw["content"]
            if isinstance(key,(str,dict,list)) and not isinstance(first(raw,ROW_KEYS),list):
                inner=decode(key)
                inner["literal"]=raw
                return inner
            if isinstance(raw,dict) and not isinstance(first(raw,ROW_KEYS),list):
                value=first(raw,TEXT_KEYS)
                if value is None:
                    raise ValueError("no recognized grid")
                inner=decode(value)
                inner["literal"]=raw
                return inner
            grids=objects(raw,flags)
            fmt="array"
        elif isinstance(raw,str):
            if HTML.search(raw):
                p=Grid()
                p.feed(raw)
                p.close()
                flags.extend(p.flags)
                if p.depth:
                    flags.append("unclosed table")
                for rows,heads,feet in p.tables:
                    grids.append(expand([[cell(t.strip(),a,h) for t,a,h in row] for row in rows],heads,feet,flags))
                fmt="html"
            elif raw.count("\t")>=2:
                grids=delimited(raw,flags,"\t")
                fmt="tsv"
            elif len(PIPE.findall(raw))>=2:
                grids=delimited(raw,flags,"|")
                fmt="pipe"
            elif raw.count(",")>=2 and "\n" in raw:
                grids=delimited(raw,flags,",")
                fmt="csv"
            else:
                raise ValueError("flat text or unfamiliar grid: transcribe only explicit boundaries")
        if not grids:
            raise ValueError("no readable grid")
    except (ValueError,csv.Error) as e:
        flags.append(str(e))
        grids=[]
        fmt="unresolved"
    return {"format":fmt,"literal":raw,"grids":grids,"review":list(dict.fromkeys(flags))}

def align(text, rows):
    """Check manually copied cells against flat text and return character intervals.
    Whitespace may move between cells. This does not prove the chosen boundaries.
    """
    if not isinstance(text,str) or not isinstance(rows,list) or not rows:
        raise ValueError("manual alignment needs flat source text and nonempty rows")
    pos=0
    spans=[]
    for i,row in enumerate(rows,1):
        if not isinstance(row,list) or not row:
            raise ValueError(f"manual row {i}: supply cells as strings")
        start=pos
        for j,cell_text in enumerate(row,1):
            if not isinstance(cell_text,str):
                raise ValueError(f"manual R{i}C{j}: keep the literal string")
            for ch in cell_text:
                if ch.isspace():
                    continue
                while pos<len(text) and text[pos].isspace():
                    pos+=1
                if pos==len(text) or text[pos]!=ch:
                    raise ValueError(f"manual R{i}C{j} at source offset {pos}: {text[pos:pos+16]!r} does not start with {ch!r}")
                pos+=1
        spans.append([start,pos])
    if text[pos:].strip():
        raise ValueError(f"manual table incomplete at offset {pos}: {text[pos:pos+24]!r}")
    return spans
