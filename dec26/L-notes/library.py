"""File evidence and annotation alignment. Paths in the index are library relative."""
import hashlib
import json
import os
import re
import stat
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from readers import clean, read, text

VERSION = "1.0"
LOCATION = ("page", "paragraph", "line")
OPTIONS = {"only", "skip", "fields", "aliases", "legend", "versions", "basis"}


def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
        return h.hexdigest()


def engine():
    return {"version": VERSION, "python": sys.version.split()[0],
            "code": {name: digest(Path(__file__).with_name(name))
                     for name in ("library.py", "readers.py", "notes.py", "contract.py")}}


def link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def inventory(root, rules):
    only = [x.rstrip("/") for x in rules.get("only", [])]
    skip = {k.rstrip("/"): v for k, v in rules.get("skip", {}).items()}
    rows = []
    dirs = []
    gaps = []

    def visit(parent):
        folder = parent.relative_to(root).as_posix()
        dirs.append(folder)
        try:
            entries = sorted(parent.iterdir(), key=lambda p: p.name)
        except OSError as error:
            gaps.append({"path": folder, "reason": type(error).__name__, "action": "obtain directory listing permission"})
            return
        for p in entries:
            name = p.relative_to(root).as_posix()
            row = {"path": name}
            control = name in ("case.json", "task.md")
            if name in skip or (only and not control and not any(
                    name == x or name.startswith(x+"/") or x.startswith(name+"/") for x in only)):
                rows.append(dict(row, state="skipped", reason=skip.get(name, "outside selection")))
                continue
            try:
                if link(p):
                    rows.append(dict(row, state="skipped", reason="link not followed"))
                    gaps.append(dict(row, reason="link", action="provide authorized regular file"))
                    continue
                info = p.stat()
                if stat.S_ISDIR(info.st_mode):
                    visit(p)
                    continue
                if not stat.S_ISREG(info.st_mode):
                    rows.append(dict(row, state="skipped", reason="non-regular entry"))
                    continue
                row.update(bytes=info.st_size, mtime_ns=info.st_mtime_ns, mode=stat.filemode(info.st_mode),
                           format=p.suffix[1:].lower())
                row.update(sha256=digest(p), state="control" if control else "read")
            except OSError as error:
                row.update(state="unreadable", reason=type(error).__name__)
                gaps.append(dict(row, action="obtain read permission or a valid copy"))
            rows.append(row)

    visit(root)
    present = set(dirs) | {r["path"] for r in rows}
    for requested in only:
        if requested not in present:
            gaps.append({"path": requested, "reason": "not found or inaccessible", "action": "check selection and rights"})
    return rows, dirs, gaps


def resolve(catalog, ref):
    paths = [r["path"] for r in catalog["files"] if r["state"] not in {"control", "skipped"}]
    values = catalog["rules"].get("aliases", {}).get(ref, [])
    if isinstance(values, str):
        values = [values]
    norm = ref.replace("\\", "/")
    found = {p for p in paths if p == norm.removeprefix("./") or
             ("/" not in norm and p.split("/")[-1] == norm)}
    # Alias targets are exact relative paths. Retain missing declarations as conflicts.
    return sorted(found | set(values))


def siblings(index, path):
    return next((group for group in index["duplicates"] if path in group), [path])


def first_hit(snippet, start, size):
    return snippet[max(0, start-35):start+size+35]


def match(units, quote, selectors=None, limit=5):
    # Preserve literal characters, punctuation and count all occurrences, even on one line.
    hits = []
    count = 0
    selected = []
    total_selected = 0
    unsupported = set()
    line_count = quote.count("\n") + 1
    for i, (at, value) in enumerate(units):
        if line_count > 1 and "line" in at and set(at) <= {"line", "page"}:
            window = units[i:i+line_count]
            if len(window) != line_count or not all(
                    pos.get("page") == at.get("page") and pos.get("line") == at["line"]+j
                    for j, (pos, _) in enumerate(window)):
                continue
            value = "\n".join(body for _, body in window)
            at = dict(at, end_line=at["line"]+line_count-1)
        start = 0
        while quote:
            offset = value.find(quote, start)
            if offset < 0:
                break
            count += 1
            hit = dict(at, column=offset+1, context=first_hit(value, offset, len(quote)))
            if len(hits) < limit:
                hits.append(hit)
            unsupported.update(k for k in (selectors or {}) if k not in at)
            if all(str(at.get(k)) == str(v) for k, v in (selectors or {}).items()):
                total_selected += 1
                if len(selected) < limit:
                    selected.append(hit)
            start = offset + 1
    if unsupported:
        return {"state": "location_unavailable", "missing": sorted(unsupported),
                "matches": count, "unverified_hits": hits}
    if total_selected:
        return {"state": "unique" if total_selected == 1 else "ambiguous",
                "matches": count, "in_scope": total_selected, "hits": selected}
    return clean({"state": "location_conflict" if count else "not_found", "matches": count,
                  "in_scope": 0, "elsewhere": hits})


def nearby(units, quote):
    if not 8 <= len(quote) <= 300:
        return {}
    best = 0.0
    candidate = {}
    for at, body in units:
        if not (0.6 * len(quote) <= len(body) <= 1.6 * len(quote)):
            continue
        s = SequenceMatcher(None, body, quote, autojunk=False)
        if s.quick_ratio() < max(0.72, best):
            continue
        ratio = s.ratio()
        if ratio > best and ratio >= 0.72:
            best = ratio
            candidate = {"at": at, "text": body, "edits": [
                [quote[c:d], body[a:b]] for op, a, b, c, d in s.get_opcodes() if op != "equal"]}
    return candidate


def version_edges(index, by_path):
    edges = []
    graph = defaultdict(set)
    for old, new, evidence in index["rules"].get("versions", []):
        a, b = resolve(index, old), resolve(index, new)
        edge = {"old": old, "new": new, "basis": evidence, "state": "unresolved"}
        if len(a) == len(b) == 1 and all(by_path.get(p, {}).get("sha256") for p in a+b) and evidence.strip():
            edge.update(before=a[0], after=b[0], state="declared")
            if by_path[a[0]]["sha256"] == by_path[b[0]]["sha256"]:
                edge["state"] = "identical_bytes"
            else:
                graph[by_path[a[0]]["sha256"]].add(by_path[b[0]]["sha256"])
        edges.append(edge)
    for edge in edges:
        if edge["state"] == "declared":
            seen = set()
            queue = [by_path[edge["after"]]["sha256"]]
            while queue:
                p = queue.pop()
                if p not in seen:
                    seen.add(p)
                    queue.extend(graph[p] - seen)
            if by_path[edge["before"]]["sha256"] in seen:
                edge["state"] = "cycle"
        if edge["state"] != "declared":
            index["issues"].append({"edge": edge, "reason": "version conflict", "action": "check dated administrative evidence"})
    return edges


def align(index, readings, name, mark):
    quote = mark.get("quote", "")
    if mark.get("embedded") and quote:
        return {"state": "embedded", "path": name, "at": mark["at"]}
    if not mark.get("source"):
        return {"state": "mark_only", "path": name, "at": mark["at"]}
    paths = resolve(index, mark["source"])
    if len(paths) != 1:
        return {"state": "ambiguous_source" if paths else "missing_source", "choices": paths}
    path = paths[0]
    if path not in readings:
        return {"state": "unavailable", "path": path}
    if not quote.strip():
        return {"state": "no_quote", "path": path}
    selectors = {k: mark[k] for k in LOCATION if k in mark}
    found = match(readings[path].units, quote, selectors)
    found["path"] = path
    if not readings[path].units:
        found["state"] = "unreadable_text"
    elif found["state"] in {"unique", "location_conflict", "not_found"} and readings[path].gaps:
        found["text_state"] = found["state"]
        found["state"] = "review"
    elif found["state"] == "unique" and any(k in mark for k in ("box", "locator", "version", "confidence")):
        found["state"] = "review"
    return found


ACTIONS = {
    "ambiguous_source": "disambiguate using full path and hash",
    "missing_source": "request original or documented alias",
    "unavailable": "verify access, mapping and scope",
    "no_quote": "retain commentary, open declared location",
    "location_conflict": "check physical vs printed page and version; keep original",
    "location_unavailable": "requested coordinate absent; inspect original layout or source mapping",
    "ambiguous": "compare surrounding text and original position",
    "not_found": "check changed wording, line breaks, OCR and source edition",
    "review": "check unverified metadata, OCR or parser gaps against original",
    "unreadable_text": "inspect source visually or request text layer",
}


def build(root, rules):
    if not root.is_dir() or link(root):
        raise ValueError("expected an ordinary input directory")
    if not isinstance(rules, dict) or set(rules) - OPTIONS:
        raise ValueError("expected a rules object with keys " + str(sorted(OPTIONS)))
    for key in ("aliases", "fields", "skip", "legend"):
        if key in rules and not isinstance(rules[key], dict):
            raise ValueError(key+" must be an object")
    if not isinstance(rules.get("only", []), list) or any(
            not isinstance(path, str) or not path for path in rules.get("only", [])):
        raise ValueError("only must be an array of relative paths")
    if "only" in rules and not rules["only"]:
        raise ValueError("empty selection; specify a path or omit only")
    files, directories, issues = inventory(root, rules)
    index = dict(engine=engine(), rules=rules, directories=directories, files=files,
                 issues=issues, duplicates=[], notes=[])
    by_path = {r["path"]: r for r in files}
    groups = defaultdict(list)
    readings = {}
    columns = rules.get("fields", {})
    if rules.get("versions") and any(not isinstance(v, list) or len(v) != 3 or
                                     not all(isinstance(s, str) for s in v) for v in rules["versions"]):
        raise ValueError("versions requires [old, new, evidence] triples")
    for row in files:
        name = row["path"]
        if row["state"] != "read" and not (
                row["state"] == "control" and name in columns):
            continue
        if row["state"] == "read":
            groups[row["sha256"]].append(name)
        reading = read(root/name, columns.get(name))
        readings[name] = reading
        if row["bytes"] == 0:
            reading.gap("empty file", "request complete copy")
        if reading.gaps:
            if row["state"] != "control":
                row["state"] = "partial"
            issues.extend(dict(g, path=name) for g in reading.gaps)
        row.update(units=len(reading.units), marks=len(reading.marks))
        if reading.meta:
            row["metadata"] = reading.meta
    index["duplicates"] = [paths for paths in groups.values() if len(paths) > 1]
    for name in sorted(set(columns) - set(readings)):
        issues.append({"path": name, "reason": "mapping unused", "action": "check path, permissions and selection"})
    for label in rules.get("aliases", {}):
        targets = resolve(index, label)
        if len(targets) != 1 or targets[0] not in readings:
            issues.append({"alias": label, "choices": targets, "reason": "unresolved alias",
                           "action": "verify each declared path, do not guess"})
    index["versions"] = version_edges(index, by_path)
    legend = rules.get("legend", {})
    repeats = {}
    seen_ids = {}
    for name, data in readings.items():
        for n, mark in enumerate(data.marks, 1):
            stable = by_path[name]["sha256"] + ":" + str(n)
            signature = (stable, json.dumps(mark, ensure_ascii=False, sort_keys=True))
            if signature in repeats:
                repeats[signature]["copies"].append(name)
                continue
            anchor = align(index, readings, name, mark)
            note = dict(key=name+"::"+str(n), carrier=name, copies=[], mark=mark, anchor=anchor)
            if "id" in mark:
                original = (name, mark["id"])
                if original in seen_ids:
                    issues.append({"keys": [seen_ids[original], note["key"]], "id": mark["id"],
                                   "reason": "repeated local id", "action": "keep separate; check native positions"})
                seen_ids.setdefault(original, note["key"])
            repeats[signature] = note
            if mark.get("color"):
                palette = legend.get(name) if isinstance(legend.get(name), dict) else legend
                meaning = palette.get(text(mark["color"]))
                if isinstance(meaning, str):
                    note["color_meaning"] = meaning
                elif meaning:
                    issues.append({"key": note["key"], "reason": "conflicting legend", "action": "check legend scope"})
            state = anchor["state"]
            if state in ACTIONS:
                issues.append({"key": note["key"], "reason": state, "action": ACTIONS[state]})
            if state in ("unique", "embedded"):
                for edge in index["versions"]:
                    if edge["state"] != "declared" or edge["before"] not in siblings(index, anchor["path"]):
                        continue
                    target = edge["after"]
                    src = readings[target]
                    check = match(src.units, mark["quote"])
                    check.update(path=target, basis=edge["basis"])
                    if edge["before"] != anchor["path"]:
                        check["via_identical_copy"] = edge["before"]
                    if not src.units:
                        check["state"] = "unreadable_text"
                    elif src.gaps:
                        check["text_state"] = check["state"]
                        check["state"] = "review"
                    elif check["state"] == "unique":
                        check["state"] = "candidate" if len(mark["quote"].strip()) >= 6 else "review"
                    elif check["state"] == "not_found":
                        near = nearby(src.units, mark["quote"])
                        if near:
                            check["candidate_diff"] = near
                    note.setdefault("comparisons", []).append(check)
                    if check["state"] != "candidate":
                        issues.append({"key": note["key"], "target": target, "reason": check["state"],
                                       "action": ACTIONS[check["state"]]})
            index["notes"].append(note)
    return index
