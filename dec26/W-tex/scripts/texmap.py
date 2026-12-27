"""Read manuscript data without invoking TeX, a shell, or project code."""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys

TEX = {".tex", ".ltx", ".tikz", ".pgf"}
PICTURES = [".pdf", ".png", ".jpg", ".jpeg", ".eps"]
COPY = TEX | set(PICTURES) | {
    ".bib", ".bst", ".cls", ".sty", ".def", ".clo", ".bbx", ".cbx", ".lbx",
    ".svg", ".csv", ".tsv", ".dat", ".txt", ".ist", ".cfg", ".fd", ".tif", ".tiff"
}
VERBATIM = re.compile(
    r"\\begin\s*\{(verbatim\*?|Verbatim|lstlisting|minted|comment|filecontents\*?)\}"
)
LINK_COMMANDS = (
    r"input|include|subfile|includegraphics|bibliography|addbibresource|"
    r"label|bibitem|(?:eq|page|auto|name|[cC]|v|V)?ref|[cC]pageref|"
    r"(?:[Pp]aren|[Tt]ext|[Aa]uto|[Ss]uper|[Ff]oot|[Ff]ull|[Ss]mart|[Nn]o|[Oo]nline|"
    r"[Ff]ootfull|[Ff]ootnote)?cite|[Cc]ite(?:p|t|alt|alp|author|yearpar|year|num|title|url|fullauthor)?"
)
LINK_HEAD = re.compile(r"\\(?P<cmd>" + LINK_COMMANDS + r")(?![a-zA-Z@])")
COMMAND = re.compile(
    r"\\(?P<cmd>documentclass|usepackage|RequirePackage|bibliographystyle|"
    + LINK_COMMANDS + "|"
    r"setmainfont|setsansfont|setmonofont|setCJKmainfont|"
    r"section|subsection|chapter|caption|title|author|begin|end)"
    r"(?![a-zA-Z@])\*?\s*(?:\[[^\[\]]*\]\s*)*"
    r"(?:\{(?P<braced>[^{}]*)\}|(?P<bare>[^\s{}\\%]+))"
)
SPECIAL = re.compile(
    r"\\(?:includeonly|import|subimport|inputfrom|includefrom|externaldocument|"
    r"newcommand|renewcommand|def|let|csname|catcode|if[a-zA-Z]*|write|read|openout|"
    r"directlua|write18|lstinputlisting|inputminted|includepdf|addplot|graphicspath|"
    r"DeclareGraphicsExtensions|(?:[Pp]aren|[Tt]ext|[Aa]uto|[Ff]oot)?cites|[cC]refrange|"
    r"begin\s*\{(?:minted|filecontents\*?)\})(?![a-zA-Z@])"
)
BIB = re.compile(r"(?im)^\ufeff?[ \t]*@([a-z]+)\s*[\{(]\s*([^\s,{}()]+)\s*,")
MULTI = {"usepackage", "RequirePackage", "bibliography", "cref", "Cref", "cpageref", "Cpageref"}
FILES = {"input", "include", "subfile", "includegraphics", "bibliography", "addbibresource"}
ENVIRONMENTS = {"equation", "align", "alignat", "gather", "multline", "table", "tabular",
                "longtable", "tabularx", "figure", "theorem", "abstract"}


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(65536), b""):
            h.update(part)
    return h.hexdigest()


def read(path):
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"Not UTF-8: {path.name}, byte offset {error.start}. Check original encoding.") from error


def inventory(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected an unlinked project directory")
    files, omitted = {}, []

    def fail(error):
        raise error

    for base, dirs, names in os.walk(root, onerror=fail):
        folder = Path(base)
        for name in sorted(dirs + names):
            path = folder / name
            name_in_project = path.relative_to(root).as_posix()
            if name.startswith(".") or name == "__pycache__":
                if name in dirs:
                    dirs.remove(name)
                continue
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError(f"Linked entry refused: {name_in_project}")
            if name in names:
                if path.suffix.lower() in COPY and path.is_file():
                    if not path.resolve().is_relative_to(root.resolve()):
                        raise ValueError(f"Outside project: {name_in_project}")
                    files[name_in_project] = path
                else:
                    omitted.append(name_in_project)
    return files, sorted(omitted)


LITERAL = re.compile(r"\\verb\*?(?![a-zA-Z])([^\s])")


def mask(text):
    """Preserve indices including CRLF. Double backslash is a control symbol."""
    chars = list(text)
    i = 0
    while i < len(text):
        if text[i] == "%":
            end = text.find("\n", i)
            end = len(text) if end == -1 else end
        elif text[i] == "\\":
            block = VERBATIM.match(text, i)
            literal = LITERAL.match(text, i)
            if block:
                closing = re.compile(r"\\end\s*\{" + re.escape(block[1]) + r"\}").search(text, block.end())
                end = closing.end() if closing else len(text)
            elif literal:
                j = text.find("\n", literal.end())
                limit = len(text) if j == -1 else j
                stop = text.find(literal[1], literal.end(), limit)
                end = limit if stop == -1 else stop + 1
            elif text.startswith(r"\end{document}", i):
                end = len(text)
            elif text[i:i+2] in (r"\\", r"\%"):
                end = i + 2
            else:
                i += 1
                continue
        else:
            i += 1
            continue
        for j in range(i, end):
            if chars[j] not in "\r\n":
                chars[j] = " "
        i = end
    return "".join(chars)


def at(name, text, pos):
    return {"file": name, "line": text.count("\n", 0, pos) + 1,
            "column": pos - text.rfind("\n", 0, pos)}


def literal(value):
    return bool(re.fullmatch(r"[\w./:+@ -]+", value)) and not any(x in value for x in ("\r", "\n"))


def tokens(name, raw, clean):
    for match in COMMAND.finditer(clean):
        cmd = match["cmd"]
        if match["bare"] and cmd != "input":
            continue
        arg = "bare" if match["bare"] else "braced"
        parts = re.finditer(r"[^,]+", match[arg]) if cmd in MULTI or "cite" in cmd.lower() else [match]
        for part in parts:
            phrase = part[0] if part is not match else match[arg]
            value = phrase.strip()
            start = match.start(arg) + (part.start() if part is not match else 0)
            start += len(phrase) - len(phrase.lstrip())
            if value and value == raw[start:start + len(value)]:
                yield {**at(name, raw, start), "command": cmd, "value": value}


def choose_main(files, main):
    if main:
        if main not in files or PurePosixPath(main).suffix.lower() not in TEX:
            raise ValueError("Missing entry. Use a project-relative path with /")
        return main
    roots = [name for name, path in sorted(files.items())
             if path.suffix.lower() in {".tex", ".ltx"} and
             re.search(r"\\documentclass\b", mask(read(path)))]
    if len(roots) != 1:
        raise ValueError(f"Specify --main explicitly. Found {len(roots)} entries: {roots}")
    return roots[0]


def close_keys(key, choices):
    # Spelling suggests possible targets. A reviewer decides identity.
    eligible = [s for s in choices if ":" not in key or s.partition(":")[0] == key.partition(":")[0]]
    return difflib.get_close_matches(key, sorted(eligible), n=4, cutoff=0.68)


def find_paths(cmd, value, names, graphics):
    if value.startswith("/") or ".." in value.split("/") or ":" in value:
        return "outside", [], []
    key = PurePosixPath(value).as_posix()
    if cmd == "includegraphics":
        extensions = PICTURES
        bases = [""] + graphics
    else:
        extensions = [".bib"] if cmd in ("bibliography", "addbibresource") else [".tex"]
        bases = [""]
    trials = [key] if PurePosixPath(key).suffix.lower() in extensions else [key + e for e in extensions]
    if cmd == "input" and key in names:
        trials.insert(0, key)
    direct = sorted({str(PurePosixPath(b) / t) for b in bases for t in trials} & names)
    if direct:
        return "resolved" if len(direct) == 1 else "ambiguous_path", direct, []
    basenames = {PurePosixPath(t).name.casefold() for t in trials}
    hints = sorted(n for n in names if PurePosixPath(n).name.casefold() in basenames)
    return "missing_file", [], hints


def scan(root, main=None):
    files, omitted = inventory(root)
    main = choose_main(files, main)
    # A previous build of the entry point must never stand in for a fresh PDF.
    for pdf in {str(PurePosixPath(main).with_suffix(".pdf")), PurePosixPath(main).stem + ".pdf"}:
        if pdf in files:
            files.pop(pdf)
            omitted.append(pdf)
    omitted.sort()
    result = {
        "entry": main, "mode": "static_only", "inventory": {n: digest(p) for n, p in sorted(files.items())},
        "omitted": omitted, "reachable": [], "dependencies": [], "requirements": [],
        "definitions": {"label": {}, "bib": {}}, "uses": [], "anchors": [],
        "issues": [], "review": [], "proposals": []
    }
    graphics, active, seen = [], set(), set()
    defs = result["definitions"]

    def issue(code, where, **evidence):
        result["issues"].append({"code": code, **where, **evidence})

    def propose(loc, target, support):
        if literal(target) and target != loc["value"]:
            result["proposals"].append({"id": len(result["proposals"]) + 1, **loc,
                                        "replace_with": target, "support": support})

    def visit(name):
        if name in seen:
            return
        seen.add(name)
        active.add(name)
        result["reachable"].append(name)
        raw = read(files[name])
        if name.lower().endswith(".bib"):
            for m in BIB.finditer(raw):
                if m[1].lower() not in {"comment", "preamble", "string"}:
                    defs["bib"].setdefault(m[2], []).append(at(name, raw, m.start(2)))
            active.remove(name)
            return
        clean = mask(raw)
        for m in SPECIAL.finditer(clean):
            result["review"].append({**at(name, raw, m.start()), "check": m[0]})
        for m in re.finditer(r"\\graphicspath\s*\{((?:\s*\{[^{}\\]*\}\s*)+)\}", clean):
            graphics[:] = re.findall(r"\{([^{}]+)\}", m[1])
        for head in LINK_HEAD.finditer(clean):
            match = COMMAND.match(clean, head.start())
            location = {**at(name, raw, head.start()), "command": head["cmd"]}
            if not match or (match["bare"] and head["cmd"] != "input"):
                result["review"].append({**location, "check": "unparsed argument, inspect braces and expansion"})
            elif not (match["braced"] or match["bare"] or "").strip():
                issue("empty_argument", location, value="")
            elif match["braced"] and match["braced"] != raw[match.start("braced"):match.end("braced")]:
                result["review"].append({**location, "check": "comment or control symbol inside argument"})
        for loc in tokens(name, raw, clean):
            cmd, value = loc["command"], loc["value"]
            if cmd in {"begin", "end", "caption", "title", "author", "section", "subsection", "chapter"}:
                if cmd not in {"begin", "end"} or value.rstrip("*") in ENVIRONMENTS:
                    result["anchors"].append(loc)
                continue
            if cmd == "nocite" and value == "*":
                result["review"].append({**loc, "check": "entire bibliography requested"})
                continue
            if not literal(value):
                result["review"].append({**loc, "check": "nonliteral or unsupported argument"})
                continue
            if cmd in FILES:
                state, targets, hints = find_paths(cmd, value, set(files), graphics)
                result["dependencies"].append({**loc, "state": state, "targets": targets})
                if state != "resolved":
                    issue(state, loc, candidates=targets or hints)
                    if len(hints) == 1:
                        replacement = hints[0]
                        if (cmd in {"input", "include", "subfile", "bibliography"}
                                and not value.lower().endswith(PurePosixPath(replacement).suffix.lower())):
                            replacement = str(PurePosixPath(replacement).with_suffix(""))
                        if cmd != "input" or " " not in replacement:
                            propose(loc, replacement, {"file": hints[0]})
                    continue
                target = targets[0]
                if cmd != "includegraphics":
                    if PurePosixPath(target).suffix.lower() not in TEX | {".bib", ".txt", ".def"}:
                        result["review"].append({**loc, "check": "non-TeX input, inspect manually"})
                    elif target in active:
                        issue("include_cycle", loc, target=target)
                    elif target in seen:
                        result["review"].append({**loc, "check": "file used more than once", "target": target})
                    else:
                        visit(target)
            elif cmd in {"label", "bibitem"}:
                group = "label" if cmd == "label" else "bib"
                defs[group].setdefault(value, []).append(loc)
            elif "cite" in cmd.lower() or cmd.lower().endswith("ref"):
                result["uses"].append({**loc, "group": "bib" if "cite" in cmd.lower() else "label"})
            else:
                suffix = {"documentclass": ".cls", "usepackage": ".sty", "RequirePackage": ".sty",
                          "bibliographystyle": ".bst"}.get(cmd, "")
                local = value + suffix if suffix and value + suffix in files else None
                result["requirements"].append({**loc, "lookup": value + suffix,
                                               "source": local or "check installation or template"})
        active.remove(name)

    visit(main)
    for kind, groups in defs.items():
        for key, locations in groups.items():
            if len(locations) > 1:
                issue("duplicate_" + kind, locations[0], key=key, locations=locations)
    broken = any(d["state"] != "resolved" and d["command"] != "includegraphics"
                 for d in result["dependencies"])
    if any(x["check"].startswith(("\\if", "\\includeonly", "\\catcode", "\\externaldocument"))
           for x in result["review"]):
        broken = True
    for loc in result["uses"]:
        kind, value = loc["group"], loc["value"]
        candidates = defs[kind]
        if value in candidates:
            continue
        hints = close_keys(value, candidates)
        issue("unresolved_" + kind, loc, candidates=hints, incomplete_graph=broken)
        if not broken and len(hints) == 1 and len(candidates[hints[0]]) == 1:
            propose(loc, hints[0], candidates[hints[0]][0])
    result["status"] = ("issues" if result["issues"] else
                        "review" if result["review"] else "no_literal_issue")
    return result


def patch(root, review, accept, dest):
    """Only replace reviewed positional tokens. Leave other files byte-identical."""
    if dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(root.resolve()):
        raise ValueError("Use a new destination outside the input tree")
    current = scan(root, review["entry"])
    if current != review:
        raise ValueError("Stale or modified review, scan the original tree again")
    selected = [p for p in current["proposals"] if p["id"] in accept]
    if not selected or len(selected) != len(set(accept)):
        raise ValueError("Select existing proposal IDs from this review")
    rewrites = {}
    diffs = []
    for name in sorted({row["file"] for row in selected}):
        original = read(root / name)
        revised = original
        changes = []
        for row in (p for p in selected if p["file"] == name):
            pos = sum(len(s) for s in original.splitlines(True)[:row["line"]-1]) + row["column"] - 1
            end = pos + len(row["value"])
            if original[pos:end] != row["value"]:
                raise ValueError("Position mismatch, stop for manual review")
            changes.append((pos, end, row["replace_with"]))
        limit = len(revised)
        for start, end, new in sorted(changes, reverse=True):
            if end > limit:
                raise ValueError("Overlapping changes")
            revised = revised[:start] + new + revised[end:]
            limit = start
        rewrites[name] = revised.encode("utf-8")
        diffs.extend(difflib.unified_diff(original.splitlines(), revised.splitlines(),
                                          "a/" + name, "b/" + name, lineterm=""))
    dest.mkdir(parents=True)
    for name in current["inventory"]:
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        data = rewrites[name] if name in rewrites else (root / name).read_bytes()
        with target.open("xb") as out:
            out.write(data)
    after = scan(dest, current["entry"])
    changed = sorted(k for k, v in current["inventory"].items() if after["inventory"][k] != v)
    if changed != sorted(rewrites):
        raise ValueError("Unexpected change, review the new tree")
    return {"accepted": selected, "changed": changed, "diff": diffs,
            "excluded_from_copy": current["omitted"], "after": after}


NUMERIC = re.compile(r"(?<!\w)[+−-]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:[Ee][+-]?\d+)?")
SYMBOLS = re.compile(r"\\(?:pm|mp|times|cdot|leq?|geq?|neq?|approx|sim|Delta|alpha|beta|mu|sigma|sum|int|frac|sqrt|partial)\b|[+−=<>&^_$±×]|(?<![a-zA-Z])-")
SCIENTIFIC = re.compile(
    r"\\(?:begin|end)\{(?:align\*?|equation\*?|tabular\*?|longtable|table\*?|figure\*?)\}|"
    r"\\(?:label|caption|includegraphics|[a-zA-Z]*cite[a-zA-Z]*|[a-zA-Z]*ref)\b"
)


def delta(before, after):
    """Present changed text, independent of whether patch or an editor produced it."""
    left, ignored_left = inventory(before)
    right, ignored_right = inventory(after)
    edits, unchanged = [], []
    for name in sorted(set(left) | set(right)):
        old = digest(left[name]) if name in left else None
        new = digest(right[name]) if name in right else None
        if old == new:
            unchanged.append(name)
            continue
        row = {"file": name, "before_sha256": old, "after_sha256": new,
               "change": "added" if old is None else "removed" if new is None else "edited"}
        if PurePosixPath(name).suffix.lower() in TEX | {".bib", ".cls", ".sty", ".csv", ".dat", ".tsv"}:
            a = read(left[name]).splitlines() if old else []
            b = read(right[name]).splitlines() if new else []
            row["hunks"] = []
            for op, i, j, k, m in difflib.SequenceMatcher(None, a, b).get_opcodes():
                if op == "equal":
                    continue
                u, v = "\n".join(a[i:j]), "\n".join(b[k:m])
                numbers = [NUMERIC.findall(s) for s in (u, v)]
                symbols = [SYMBOLS.findall(s) for s in (u, v)]
                hunk = {"before_line": i + 1, "before": a[i:j], "after_line": k + 1, "after": b[k:m],
                        "numbers_changed": numbers[0] != numbers[1], "symbols_changed": symbols[0] != symbols[1],
                        "structure_or_key": bool(SCIENTIFIC.search(u + "\n" + v))}
                if hunk["numbers_changed"]:
                    hunk["numbers_before"], hunk["numbers_after"] = numbers
                if hunk["symbols_changed"]:
                    hunk["symbols_before"], hunk["symbols_after"] = symbols
                row["hunks"].append(hunk)
            if not row["hunks"]:
                row["check"] = "Bytes changed while split lines match, inspect line endings"
        edits.append(row)
    return {"changes": edits, "byte_identical": unchanged, "ignored_before": ignored_left,
            "ignored_after": ignored_right, "scope": "Line and token differences are review aids, not proof of meaning"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    a = sub.add_parser("scan", help="map reachable files, literal references and evidence")
    a.add_argument("root", type=Path)
    a.add_argument("--main")
    b = sub.add_parser("patch", help="apply selected proposals to a fresh project copy")
    b.add_argument("root", type=Path)
    b.add_argument("--review", type=Path, required=True)
    b.add_argument("--accept", required=True, help="comma-separated IDs from a reviewed scan")
    b.add_argument("--dest", type=Path, required=True)
    c = sub.add_parser("delta", help="compare original and edited project trees, including manual changes")
    c.add_argument("root", type=Path)
    c.add_argument("dest", type=Path)
    for p in (a, b, c):
        p.add_argument("--out", type=Path, help="new UTF-8 JSON file outside project, default stdout")
    args = parser.parse_args()
    try:
        if args.out and (args.out.exists() or args.out.resolve().is_relative_to(args.root.resolve()) or
                         (args.action != "scan" and args.out.resolve().is_relative_to(args.dest.resolve()))):
            raise ValueError("Use a new report path outside both project trees")
        if args.action == "scan":
            data = scan(args.root, args.main)
        elif args.action == "delta":
            data = delta(args.root, args.dest)
        else:
            data = patch(args.root, json.loads(read(args.review)),
                         [int(i) for i in args.accept.split(",")], args.dest)
        text = json.dumps(data, ensure_ascii=False, indent=2)
        if args.out:
            with args.out.open("x", encoding="utf-8", newline="\n") as f:
                f.write(text + "\n")
            if args.action == "delta":
                print(len(data["changes"]), "changed,", len(data["byte_identical"]), "byte-identical")
            else:
                status = data.get("after", data)
                print(status["status"], len(status["issues"]), "issues,", len(status["proposals"]), "proposals")
        else:
            print(text)
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        print(f"Cannot {args.action}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
