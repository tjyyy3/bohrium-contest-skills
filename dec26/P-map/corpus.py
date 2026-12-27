"""Read paragraph records locally, without manufacturing source or paragraph IDs."""
import json
import re
from collections import defaultdict
from pathlib import Path


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def first(obj, *names):
    return next((obj[k] for k in names if k in obj and obj[k] not in ("", None, [], {})), "")


SOURCE = ("source_id", "paper_id", "doc_id", "document_id", "sourceId")
PID = ("paragraph_id", "jats_paragraph_id", "para_id", "pid", "paragraphId")
DOCS = ("sources", "papers", "documents", "articles", "entries")
ROWS = ("paragraphs", "paras", "records", "passages")
CONTAINERS = DOCS + ROWS + ("corpus", "items", "materials", "material", "sections",
                             "body", "data", "content", "text", "input", "abstract", "results")


def references(obj):
    """Manifest rows may be a list or a mapping keyed by source ID."""
    if isinstance(obj, list):
        for item in obj:
            yield from references(item)
    if isinstance(obj, dict):
        if first(obj, *SOURCE, "id") != "" and not any(isinstance(obj.get(k), (dict, list)) for k in DOCS):
            yield obj
        else:
            for key, item in obj.items():
                if key in DOCS + ("corpus", "files", "materials", "items", "data"):
                    yield from references(item)
                elif isinstance(item, dict) and first(item, *SOURCE, "doi", "title", "material_file"):
                    yield dict(item, source_id=first(item, *SOURCE, "id") or key)


def records(obj, source="", section="", parent="", mapped_id=""):
    if isinstance(obj, list):
        for item in obj:
            yield from records(item, source, section, parent)
        return
    if isinstance(obj, str) and parent in ROWS:
        yield source, mapped_id, section, obj
        return
    if not isinstance(obj, dict):
        return
    sid = first(obj, *SOURCE)
    if sid == "" and isinstance(obj.get("source"), str):
        sid = obj["source"]
    if sid == "" and parent in DOCS:
        sid = obj.get("id", mapped_id)
    if sid != "":
        source = sid
    heading = first(obj, "section", "section_title", "heading", "sec")
    if parent == "sections" and not heading:
        heading = first(obj, "title", "name")
    if heading:
        section = heading
    pid = first(obj, *PID)
    if pid == "" and parent in ROWS:
        pid = mapped_id
    body = first(obj, "text", "paragraph_text", "paragraph", "linearized_text", "content", "body", "value")
    if isinstance(body, str) and body and (pid != "" or parent in ROWS or "id" in obj):
        yield source, pid if pid != "" else first(obj, "id"), section, body
        return
    for k in CONTAINERS:
        v = obj.get(k)
        if isinstance(v, dict) and k in DOCS + ROWS and not first(v, *PID, *SOURCE, "text", "id", "paragraphs"):
            for key, item in v.items():
                if k in ROWS and isinstance(item, list):
                    yield from records(item, key, section, k)
                else:
                    yield from records(item, "" if k in DOCS else source, section, k, key)
        elif isinstance(v, (list, dict)):
            yield from records(v, "" if k in DOCS else source, section, k)


class Corpus:
    def __init__(self, root):
        self.root = Path(root)
        self.problems, self.rows, self.sources, self.refs = [], {}, {}, {}
        self.case = self.load(self.root / "case.json")
        if not isinstance(self.case, dict) or "case_id" not in self.case:
            self.warn("missing_input", "case.json / case_id")
            self.case = self.case if isinstance(self.case, dict) else {}
        manifest = self.locate("corpus-manifest.json")
        files = {}
        if manifest:
            for row in references(self.load(manifest)):
                sid = str(first(row, *SOURCE, "id"))
                meta = {k: row[k] for k in ("doi", "title", "authors", "license", "source_hash", "sha256", "source_sha256") if k in row}
                self.sources.setdefault(sid, {}).update(meta)
                name = first(row, "material_file", "file", "path", "source_file")
                if isinstance(name, str) and name:
                    files[Path(name).name] = sid
        main = self.locate("material.json")
        paths = [f for f in [main, self.locate("primary-material.json"), self.locate("secondary-material.json")] if f]
        for name in files:
            if name.endswith(".json") and name not in ("case.json", "corpus-manifest.json"):
                alt = self.locate(name)
                if alt and alt not in paths:
                    paths.append(alt)
        if not paths:
            paths = [self.root / "case.json"]
        redundant = 0
        known = defaultdict(set)
        indexed = set()
        for f in paths:
            name = f.relative_to(self.root).as_posix()
            obj = self.case if f.name == "case.json" else self.load(f)
            # A single article may inherit its manifest ID. A combined index must not.
            fallback = "" if f == main else files.get(f.name, "")
            skipped = 0
            for sid, pid, section, body in records(obj, fallback):
                if sid == "" and len(known[str(pid), body]) == 1:
                    sid = next(iter(known[str(pid), body]))
                if sid in (None, "") or pid in (None, "") or not body.strip():
                    skipped += 1
                    continue
                key = str(sid), str(pid)
                if f != main and key not in self.rows and (key[0], body) in indexed:
                    redundant += 1
                    continue
                if key in self.rows:
                    if body != self.rows[key]["text"]:
                        self.warn("source_mismatch", [*key, self.rows[key]["file"], name])
                    else:
                        redundant += 1
                    continue
                self.sources.setdefault(key[0], {})
                self.rows[key] = dict(source_id=sid, paragraph_id=pid, section=section, text=body, file=name)
                known[key[1], body].add(key[0])
                if f == main:
                    indexed.add((key[0], body))
            if skipped and (f == main or not main):
                self.warn("missing_locator_or_text", [name, skipped])
        self.redundant = redundant
        self.refs = defaultdict(list)
        for key, row in self.rows.items():
            self.refs[":".join(key)].append(key)
            self.refs[key[1]].append(key)
        for sid, meta in self.sources.items():
            meta.update(source_id=next((r["source_id"] for (s, _), r in self.rows.items() if sid == s), sid),
                        paragraphs=sum(s == sid for s, _ in self.rows))
            if not meta["paragraphs"]:
                self.warn("missing_material", sid)
        if not self.rows:
            if next(self.root.rglob("*.pdf"), None):
                self.warn("unsupported_format", "PDF detected. Obtain verified structured text and original IDs, no page inference.")
            else:
                self.warn("missing_material" if paths[0].name == "case.json" else "unreadable_material",
                          "Need structured text with source_id and paragraph_id. Check manifest, input paths and parsing.")
        if len({k[0] for k in self.rows}) < 2:
            self.warn("one_or_no_paper", "Two independent papers required")
        by_doi, by_text = {}, {}
        for sid, meta in self.sources.items():
            doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", str(meta.get("doi") or "").lower().strip())
            texts = tuple(sorted(r["text"].strip() for (s, _), r in self.rows.items() if s == sid))
            for index, val in ((by_doi, doi), (by_text, texts)):
                if val and index.setdefault(val, sid) != sid:
                    self.warn("check_duplicate_paper", [index[val], sid])
                    break

    def warn(self, kind, where):
        self.problems.append(dict(kind=kind, detail=where))

    def locate(self, name):
        found = sorted(self.root.rglob(name))
        if len(found) > 1:
            self.warn("ambiguous_file", name)
            return None
        return found[0] if found else None

    def load(self, path):
        try:
            return read(path)
        except (OSError, ValueError) as e:
            self.warn("missing_input" if isinstance(e, OSError) else "parse_failure", [path.name, type(e).__name__])
            return {}

    def get(self, ref):
        if isinstance(ref, list) and len(ref) == 2:
            key = tuple(map(str, ref))
            if key in self.rows:
                return self.rows[key]
        elif len(self.refs.get(str(ref), [])) == 1:
            return self.rows[self.refs[str(ref)][0]]
        raise ValueError(f"absent or ambiguous paragraph {ref!r}, supply [source_id, paragraph_id]")


END = re.compile(r"[。！？!?]|\.(?=\s|$)")
RISK = re.compile(r"\b(?:not|no|never|without|neither|lack\w*|fail\w* to|may|might|could|suggest\w*|review|previous\w*|reported|unclear|non[- ]significant)\b|未|无|不|可能|推测|综述|据报道", re.I)


def spans(text, literal, whole_number=False):
    if not isinstance(literal, str) or not literal.strip():
        raise ValueError("empty or non-string literal")
    left = r"(?<![a-zA-Z0-9])" if literal[0].isascii() and literal[0].isalnum() else ""
    right = r"(?![a-zA-Z0-9])" if literal[-1].isascii() and literal[-1].isalnum() else ""
    if whole_number and literal[0].isdecimal():
        left += r"(?<![+\-−])(?<!\d[.,])"
    if whole_number and literal[-1].isdecimal():
        right += r"(?![.,]\d)"
    return [(m.start(), m.end()) for m in re.finditer(left + re.escape(literal) + right, text)]


def cite(row, cue, groups=()):
    """Bind to one verbatim cue and closest match per anchor group, then expand to sentence."""
    text = row["text"]
    marks = spans(text, cue)
    if len(marks) != 1:
        raise ValueError(f"{len(marks)} matches for {cue!r}, use a unique exact phrase")
    a, b = marks[0]
    chosen = []
    for group in groups:
        choices = [(max(b, r)-min(a, l), -len(word), l, r, word) for word in group for l, r in spans(text, word, whole_number=True)]
        if not choices:
            raise ValueError(f"unmatched literal, check {group!r} in this paragraph")
        _, _, l, r, word = min(choices)
        chosen.append(word)
        a, b = min(a, l), max(b, r)
    start = max((m.end() for m in END.finditer(text) if m.end() <= a), default=0)
    stop = END.search(text, b - 1)
    end = stop.end() if stop else len(text)
    if end - start > 420:
        start, end = max(start, a - 55), min(end, b + 55)
    if end - start > 540:
        raise ValueError("anchors too far apart, select a shorter claim")
    while text[start].isspace():
        start += 1
    ev = {k: v for k, v in row.items() if k != "text"}
    ev.update(quote=text[start:end], start=start, end=end)
    return ev, chosen
