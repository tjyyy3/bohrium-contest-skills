"""Read existing build evidence. Never execute a manuscript or a build command."""
import argparse
import json
from pathlib import Path, PurePosixPath
import re
import sys

from texmap import digest, read

LOCATION = re.compile(r"^(?:\./)?(.+?\.(?:tex|ltx|sty|cls|aux|bbl|tikz|pgf)):(\d+):\s*(.*)", re.I)
CATEGORIES = [
    ("missing_class", r"\.cls['’]?\s+not found"),
    ("missing_package", r"\.(?:sty|def|clo|bst)['’]?\s+not found|couldn't open style file"),
    ("missing_font", r"font.+(?:not found|cannot be found|not loadable)|fontspec error|font .*unavailable"),
    ("missing_file", r"file .*not found|couldn't open database file|cannot determine size of graphic"),
    ("undefined_command", r"undefined control sequence"),
    ("alignment", r"extra alignment tab|misplaced \\(?:noalign|omit)|misplaced alignment tab"),
    ("math_or_group", r"missing \$|missing [}{]|extra [}]|runaway argument|ended by \\end|file ended while"),
    ("access", r"can't write|permission denied|not allowed|not writable"),
    ("missing_glyph", r"missing character:|unicode character .*not set up"),
    ("duplicate", r"multiply defined|multiply-defined|repeated entry|duplicate destination"),
    ("citation", r"citation .*undefined|undefined citations|database entry for|empty .+ in |didn't find"),
    ("reference", r"reference .*undefined|undefined references"),
    ("rerun", r"rerun (?:to|get|latex)|please \(?re\)?run|label\(s\) may have changed"),
    ("layout", r"(?:over|under)full \\[hv]box|float too large|too many unprocessed floats"),
    ("fatal", r"^!| error:|emergency stop|fatal error|^error -|^i found no|error message"),
    ("warning", r"warning[: -]|^warn -"),
]


def classify(line):
    for category, pattern in CATEGORIES:
        if re.search(pattern, line, re.I):
            return category


def messages(lines, filename):
    found = []
    for i, raw in enumerate(lines):
        loc = LOCATION.match(raw)
        message = (loc[3] if loc else raw).strip()
        category = classify(message) or ("error_at_line" if loc else None)
        if not category:
            continue
        item = {"log": filename, "line": i + 1, "kind": category, "text": message}
        if not loc and message.startswith("!"):
            for j in range(i + 1, min(i + 13, len(lines))):
                if lines[j].startswith("!"):
                    break
                loc = LOCATION.match(lines[j])
                if loc:
                    item["location_line"] = j + 1
                    break
        if loc:
            item["engine_location"] = {"file": loc[1], "line": int(loc[2])}
        if message.startswith("!") or loc:
            context = next((s.strip() for s in lines[i + 1:i + 14] if re.match(r"l\.\d+", s)), "")
            if context:
                item["excerpt"] = context
        found.append(item)
    return found


def link(signals, source):
    """Map named dependencies to declarations independently of the TeX stop line."""
    for item in signals:
        kind, text = item["kind"], item["text"]
        if kind in {"missing_class", "missing_package", "missing_font"}:
            pool = source["requirements"]
        elif kind == "missing_file":
            pool = source["dependencies"]
        elif kind in {"reference", "citation"}:
            group = "label" if kind == "reference" else "bib"
            pool = [loc for loc in source["uses"] if loc["group"] == group]
        else:
            continue
        matches = []
        for loc in pool:
            key = loc.get("lookup", loc["value"])
            pattern = r"(?<![\w:./-])" + re.escape(key)
            if kind == "missing_file":
                pattern += r"(?:\.(?:tex|pdf|png|jpg|jpeg|eps|bib))?"
            if re.search(pattern + r"(?![\w:./-])", text):
                matches.append({k: loc[k] for k in ("file", "line", "column", "command", "value")})
        if matches:
            item["source_matches"] = matches


def local(base, name):
    """Look up evidence under the specified build root only."""
    if (not name or name.startswith("/") or ":" in name or "\\" in name or
            ".." in PurePosixPath(name).parts):
        return None
    p = base / name
    if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(base.resolve()):
        return p
    return None


def lines_of(path):
    return path.read_bytes().decode("utf-8", "replace").splitlines() if path else []


def state_of(base, stem):
    pending = [stem + ".aux"]
    files, labels, bib, missing = {}, {}, {}, []
    visited = set()
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        path = local(base, name)
        if not path:
            missing.append(name)
            continue
        files[name] = digest(path)
        for n, line in enumerate(lines_of(path), 1):
            child = re.match(r"\\@input\{([^{}]+\.aux)\}", line)
            if child:
                pending.append(child[1])
            label = re.match(r"\\newlabel\{([^{}]+)\}\{\{([^{}]*)\}\{([^{}]*)\}", line)
            ref = re.match(r"\\bibcite\{([^{}]+)\}\{([^}]*)", line)
            if label:
                labels.setdefault(label[1], []).append({"aux": name, "line": n,
                                                        "number": label[2], "page": label[3]})
            if ref:
                bib.setdefault(ref[1], []).append({"aux": name, "line": n, "number": ref[2].lstrip("{")})
    for ext in [".toc", ".out", ".bbl", ".lof", ".lot", ".bcf", ".run.xml", ".ind", ".gls"]:
        path = local(base, stem + ext)
        if path:
            files[path.name] = digest(path)
    return files, labels, bib, missing


def observe(source, log, number, exit_code=None, previous=None, bib_exit=None, source_dir=None):
    base, stem = log.parent, log.stem
    if not log.is_file() or log.is_symlink() or log.suffix != ".log":
        raise ValueError("Expected a regular .log file")
    if number < 1:
        raise ValueError("Pass numbers start at 1")
    lines = lines_of(log)
    blg = local(base, stem + ".blg")
    biblines = lines_of(blg)
    signals = messages(lines, log.name) + messages(biblines, stem + ".blg")
    link(signals, source)
    files, labels, bib, absent_aux = state_of(base, stem)
    bbl = lines_of(local(base, stem + ".bbl"))
    entries = re.findall(r"\\(?:bibitem(?:\s*\[[^\]]*\])?|entry)\s*\{([^{}]+)\}", "\n".join(bbl))
    progress = next((line for line in reversed(lines) if "Output written on" in line), "")
    pdf = local(base, stem + ".pdf")
    fls = local(base, stem + ".fls")
    opened = {line[6:].replace("\\", "/").removeprefix("./")
              for line in lines_of(fls) if line.startswith("INPUT ")}
    opened.update(m[1].strip().removeprefix("./") for text in biblines
                  if (m := re.search(r"Database file #\d+:\s*(.+)", text)))
    expected = set(source["reachable"])
    for dep in source["dependencies"]:
        expected.update(dep["targets"])
    for req in source["requirements"]:
        if req["source"] in source["inventory"]:
            expected.add(req["source"])
    recorded = sorted(n for n in expected if n in opened)
    unchecked = sorted(expected - set(recorded))
    root = source_dir or base
    changed = []
    for n in sorted(expected):
        p = local(root, n)
        if not p or digest(p) != source["inventory"].get(n):
            changed.append(n)
    backend = any(dep["command"] in ("bibliography", "addbibresource")
                  for dep in source["dependencies"])
    missing = []
    for loc in source["uses"]:
        key = loc["value"]
        if loc["group"] == "label":
            proved = len(labels.get(key, [])) == 1
        else:
            proved = (entries.count(key) == 1 if backend else key in bib)
            if backend and not local(base, stem + ".bcf"):
                proved = proved and len(bib.get(key, [])) == 1
        if not proved:
            missing.append(loc)
    versions = [s.strip() for s in lines if re.match(r"\s*\S+\.(?:cls|sty)\s+\d{4}[/\-]", s)]
    state_id = {"entry": source["entry"], "job": stem, "inventory": source["inventory"],
                "engine": lines[0].split("  ")[0] if lines else ""}
    comparable = bool(previous and previous.get("identity") == state_id
                      and previous.get("pass") == number - 1 and previous.get("tex_exit") == 0
                      and previous.get("completed") and not previous.get("source_mismatch")
                      and not previous.get("missing_aux"))
    stable = comparable and bool(files) and previous.get("state") == files and not absent_aux
    completed = bool(progress and stem + ".pdf" in progress and pdf and pdf.stat().st_size > 0)
    notes = []
    if exit_code is None or (backend and bib_exit is None):
        notes.append("Exit history incomplete")
    if not completed:
        notes.append("No completed PDF documented for this pass")
    if not stable:
        notes.append("Need two adjacent successful passes with matching auxiliary state")
    if absent_aux or missing:
        notes.append("Auxiliary labels, citations or inputs not fully verified")
    if backend and (not blg or not local(base, stem + ".bbl")):
        notes.append("Bibliography backend evidence is incomplete")
    if unchecked or changed:
        notes.append("Recorded inputs or current source hashes incomplete")
    if source["issues"] or source["review"]:
        notes.append("Review the source scan")
    if signals:
        notes.append("Inspect compiler or bibliography diagnostics")
    failed = (exit_code not in (0, None) or bib_exit not in (0, None)
              or any(s["kind"] in {"fatal", "error_at_line"} for s in signals))
    return {
        "status": "failed" if failed else "needs_review" if notes else "logs_converged",
        "pass": number, "identity": state_id, "tex_exit": exit_code, "bib_exit": bib_exit,
        "completed": completed, "completion": progress, "notes": notes,
        "signals": signals, "versions": versions, "recorded_inputs": recorded,
        "unconfirmed_inputs": unchecked, "source_mismatch": changed,
        "state": files, "stable": stable, "labels": labels, "bibcite": bib, "bbl_keys": entries,
        "missing_aux": absent_aux, "unproved_uses": missing,
        "hashes": {p.name: digest(p) for p in (log, blg, pdf, fls) if p}
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scan", type=Path, help="JSON from texmap scan, or patch report")
    parser.add_argument("log", type=Path)
    parser.add_argument("--pass-number", type=int, required=True)
    parser.add_argument("--tex-exit", type=int)
    parser.add_argument("--bib-exit", type=int)
    parser.add_argument("--previous", type=Path, help="snapshot saved after the preceding TeX pass")
    parser.add_argument("--source-dir", type=Path, help="same source tree if separate from log directory")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        source = json.loads(read(args.scan))
        prior = json.loads(read(args.previous)) if args.previous else None
        report = observe(source.get("after", source), args.log, args.pass_number,
                         args.tex_exit, prior, args.bib_exit, args.source_dir)
        text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.out:
            with args.out.open("x", encoding="utf-8", newline="\n") as f:
                f.write(text + "\n")
            print(report["status"], *report["notes"], sep="\n")
        else:
            print(text)
    except (ValueError, OSError, TypeError, AttributeError, KeyError) as error:
        print(f"Cannot read evidence: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
