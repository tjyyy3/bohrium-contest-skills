"""Local annotation and library operations. All output is UTF-8 JSON."""
import argparse
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

from contract import check, load, workorder
from library import LOCATION, build, digest, link, match, resolve, siblings
from readers import read, text


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2)


def summary(index):
    return {"case_id": index.get("case_id", "(no case)"),
            "files": dict(Counter(f["state"] for f in index["files"])),
            "duplicate_groups": len(index["duplicates"]),
            "notes": len(index["notes"]),
            "anchors": dict(Counter(n["anchor"]["state"] for n in index["notes"])),
            "issues": len(index["issues"]),
            "review": index["issues"][:4]}


def gather(root, rules):
    data = build(root, rules)
    if any(r["path"] == "case.json" and r["state"] == "control" for r in data["files"]):
        try:
            order = workorder(root)
            if "case_id" in order:
                data["case_id"] = order["case_id"]
        except ValueError as error:
            data["issues"].append({"path": "case.json", "reason": str(error),
                                   "action": "obtain a valid workorder; case ID not assigned"})
    return data


def outside(root, path):
    if path.resolve().is_relative_to(root.resolve()):
        raise ValueError("use a destination outside the source tree")


def source_file(root, index, name):
    row = next((r for r in index["files"] if r["path"] == name and r.get("sha256")), None)
    p = root / name
    if row is None or not p.resolve().is_relative_to(root.resolve()) or link(root):
        raise ValueError("not an indexed file within source scope")
    for part in Path(name).parts:
        root = root / part
        if link(root):
            raise ValueError("link in source path")
    if digest(p) != row["sha256"]:
        raise ValueError("source changed; rebuild index before use: "+name)
    return p, row


def selected(index, ref):
    paths = resolve(index, ref)
    if len(paths) != 1:
        raise ValueError("missing or ambiguous source: " + ref + " " + str(paths))
    return paths[0]


def recovery(args, index):
    name = selected(index, args.source)
    source, row = source_file(args.root, index, name)
    target = args.destination
    outside(args.root, target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as f, target.open("xb") as g:
        shutil.copyfileobj(f, g)
    after = digest(target)
    return {"action": "copy", "source": name, "before": "destination absent",
            "source_sha256": row["sha256"], "destination": target.as_posix(),
            "sha256": after, "verified": after == row["sha256"],
            "undo": "remove only this new copy after checking its digest and obtaining approval"}


def normalized(s):
    return " ".join(text(s).casefold().split())


def find(index, args):
    targets = siblings(index, selected(index, args.source)) if args.source else []
    compare = selected(index, args.compare_to) if args.compare_to else ""
    terms = list(map(normalized, args.terms))
    rows = []
    files = {row["path"]: row for row in index["files"]}
    if args.files:
        if any(getattr(args, name) for name in ("compare_to", "key", "id", "tag", "since", "until", "kind",
                                               "topic", "entity", "author", "color")):
            raise ValueError("use --files with terms, --source and/or --state")
        aliases = {}
        for alias in index["rules"].get("aliases", {}):
            for name in resolve(index, alias):
                aliases.setdefault(name, []).append(alias)
        for path, f in files.items():
            if (targets and path not in targets) or (args.state and f["state"] != args.state):
                continue
            body = normalized([path, aliases.get(path, []), f.get("sha256", ""), f.get("metadata", {})])
            if not terms or (any if args.either else all)(q in body for q in terms):
                rows.append(dict(f, aliases=aliases.get(path, [])))
        return {"total": len(rows), "results": rows[args.offset:args.offset+args.limit]}
    for note in index["notes"]:
        mark = note["mark"]
        anchor = note["anchor"]
        if targets and not set(targets).intersection([note["carrier"], *note["copies"], anchor.get("path")]):
            continue
        if compare and not any(c["path"] == compare for c in note.get("comparisons", [])):
            continue
        if args.state and args.state != anchor["state"]:
            continue
        if args.key and args.key != note["key"]:
            continue
        if any(getattr(args, k) and normalized(mark.get(k, "")) != normalized(getattr(args, k))
               for k in ("kind", "color", "author", "topic", "id")):
            continue
        if args.tag and normalized(args.tag) not in list(map(normalized, mark.get("tags", []))):
            continue
        date = mark.get("date", "")[:10]
        if (args.since or args.until) and (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date)
                or args.since and date < args.since or args.until and date > args.until):
            continue
        body = normalized([mark.get(k, "") for k in
                           ("id", "source", "quote", "comment", "unclassified", "topic", "entity", "tags", "author")] +
                          [note.get("color_meaning", ""), note["carrier"], anchor.get("path", "")])
        if args.entity and normalized(args.entity) not in normalized(mark.get("entity", "")):
            continue
        if terms and not (any if args.either else all)(q in body for q in terms):
            continue
        paths = [note["carrier"], anchor.get("path")] + [c["path"] for c in note.get("comparisons", [])]
        evidence = {name: files[name]["sha256"] for name in paths if files.get(name, {}).get("sha256")}
        rows.append(dict(note, sha256=evidence))
    return {"total": len(rows), "results": rows[args.offset:args.offset+args.limit]}


def lookup(args, index):
    names = ([selected(index, args.source)] if args.source else
             [r["path"] for r in index["files"] if r["state"] in {"read", "partial"}])
    selectors = {k: getattr(args, k) for k in LOCATION if getattr(args, k) is not None}
    if not args.source and not args.quote:
        raise ValueError("give an exact quote or --source")
    results, gaps = [], []
    for name in names:
        p, row = source_file(args.root, index, name)
        data = read(p, index["rules"].get("fields", {}).get(name))
        gaps.extend(dict(g, path=name) for g in data.gaps)
        if args.quote:
            found = match(data.units, args.quote, selectors, args.limit)
            if found["matches"] or args.source:
                results.append(dict(found, path=name, sha256=row["sha256"]))
        else:
            for at, body in data.units:
                if all(str(at.get(k)) == str(v) for k, v in selectors.items()):
                    results.append({"path": name, "at": at, "body": body, "sha256": row["sha256"]})
    return {"total_results": len(results), "results": results[args.offset:args.offset+args.limit],
            "gaps": gaps}


def citation(index, key):
    note = next((n for n in index["notes"] if n["key"] == key), None)
    if note is None:
        raise ValueError("unknown note key; look up the key with find")
    mark = note["mark"]
    anchor = note["anchor"]
    digests = {f["path"]: f["sha256"] for f in index["files"] if f.get("sha256")}
    carrier = note["carrier"]
    card = {"key": key, "annotation": {"file": carrier, "at": mark["at"],
            "sha256": digests[carrier], "kind": mark["kind"]}, "anchor_state": anchor["state"]}
    if "id" in mark:
        card["annotation"]["id"] = mark["id"]
    if "comment" in mark:
        card["reader_comment"] = mark["comment"]
    if anchor["state"] not in {"embedded", "unique"}:
        card["withheld"] = "No verified text location. Inspect the mark and its source."
        return card
    source = anchor["path"]
    card["original"] = {"path": source, "sha256": digests[source],
                        "at": anchor["at"] if "at" in anchor else anchor["hits"][0]}
    if mark.get("fragments"):
        card["original"]["selected_fragments"] = mark["fragments"]
    else:
        card["original"]["quote"] = mark["quote"]
    if note.get("comparisons"):
        card["compare_before_reuse"] = [dict(c, sha256=digests[c["path"]]) for c in note["comparisons"]]
    return card


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(required=True, dest="action")
    for command, help_text in (
        ("build", "read actual files into a NEW index outside the source tree"),
        ("find", "search indexed annotations and comments (all terms by default)"),
        ("open", "read source units or locate a literal after hashing the file"),
        ("copy", "restore a verified byte copy to a NEW destination"),
        ("cite", "replay first, then separate source text, reader comment and other editions"),
        ("replay", "recompute the index and compare all data"),
        ("check", "lint result JSON against case.json; review prose separately")):
        a = actions.add_parser(command, help=help_text)
        if command != "find":
            a.add_argument("root", type=Path)
        if command == "check":
            a.add_argument("result", type=Path)
        else:
            a.add_argument("index", type=Path)
        if command == "build":
            a.add_argument("--rules", type=Path)
        if command in ("open", "find"):
            a.add_argument("--source")
            a.add_argument("--limit", type=int, default=8)
            a.add_argument("--offset", type=int, default=0)
        if command == "find":
            a.add_argument("terms", nargs="*")
            for name in ("state", "tag", "kind", "color", "author", "entity", "topic", "since", "until", "key", "id"):
                a.add_argument("--"+name)
            a.add_argument("--either", action="store_true")
            a.add_argument("--compare-to", help="filter old annotations by declared comparison target")
            a.add_argument("--files", action="store_true", help="search inventory paths, aliases, hashes and metadata")
        if command == "open":
            a.add_argument("quote", nargs="?")
            for name in LOCATION:
                a.add_argument("--"+name, type=int)
        if command == "cite":
            a.add_argument("key")
        if command == "copy":
            a.add_argument("source")
            a.add_argument("destination", type=Path)
    return p


def execute(argv=None):
    args = parser().parse_args(argv)
    action = args.action
    if action == "build":
        outside(args.root, args.index)
        index = gather(args.root, load(args.rules) if args.rules else {})
        data = dumps(index)
        args.index.parent.mkdir(parents=True, exist_ok=True)
        with args.index.open("x", encoding="utf-8", newline="\n") as f:
            f.write(data+"\n")
        out = summary(index)
    elif action == "check":
        out = check(workorder(args.root), load(args.result))
    else:
        index = load(args.index)
        if action == "find":
            out = find(index, args)
        elif action == "open":
            out = lookup(args, index)
        elif action == "copy":
            out = recovery(args, index)
        else:
            other = gather(args.root, index["rules"])
            changed = sorted(k for k in set(index)|set(other) if index.get(k) != other.get(k))
            if action == "cite" and not changed:
                out = citation(other, args.key)
            else:
                out = {"verified": not changed, "changed_sections": changed, "summary": summary(other)}
                if action == "cite":
                    out["withheld"] = "Rebuild and review changed inputs before citing."
    return out


def main():
    out = execute()
    print(dumps(out))
    return int(bool(out.get("errors")) or out.get("verified") is False)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(dumps({"error": type(error).__name__, "detail": str(error),
                     "action": "check paths, access, data and rules; inspect partial copies before retry"}), file=sys.stderr)
        sys.exit(2)
