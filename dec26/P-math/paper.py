"""Paper equations | offline CLI. Run python -I -B paper.py --help."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from delivery import Builder, check, contract, draft, replay, metadata
from quantities import run
from reader import Index, read_json, concordance


def encoded(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)


def save(path, s):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(s + "\n", encoding="utf-8", newline="\n")
    tmp.replace(path)


def snippet(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1] + "…"


def casefile(base):
    case = read_json(base / "case.json")
    if not isinstance(case, dict) or "case_id" not in case:
        raise ValueError("missing case_id: consult original case")
    return case


def fline(key, r):
    src = r["source"]
    loc = " ".join(src["ids"] + [src["label"]])
    tag = " ! " if r["flags"] else " "
    return (key + tag + r["form"] + " " + loc + " " + snippet(r["latex"], 200) +
            " | " + " ".join(r["contexts"][:3]) + " | refs " + " ".join(r["xref_from"][:6]))


def pline(key, r, limit):
    return key + " " + r["file"] + " " + r["at"] + "  " + snippet(r["text"], limit)


def scan(args):
    base, work = args.input.resolve(), args.work.resolve()
    if work.is_relative_to(base):
        raise ValueError("choose a work directory outside input")
    case = casefile(base)
    index = Index().scan(base)
    if not (base / "task.md").is_file():
        index["warnings"].append("task.md absent at input root: check supplied task location")
    index["case_id"] = case["case_id"]
    index["case_material"] = case
    index["fields"] = contract(case)
    index["input_root"] = str(base)
    index["output_contract"] = case.get("output_contract", {})
    fs = index["formulas"]
    ss = index["sources"]
    display = [k for k, v in fs.items() if "inline" not in v["form"]]
    lines = ["Case " + str(case["case_id"]) + " | check task.md and original case.json",
           "Field candidates: " + ", ".join(index["fields"]),
           "%d MathML records (%d not tagged inline), %d passages. '!' = inspect raw." % (len(fs), len(display), len(ss))]
    lines.extend("Warning: " + s for s in index["warnings"][:20])
    lines.extend(f["file"] + " | " + f["state"] for f in index["files"][:15])
    overview = lines.copy()
    for label, seq in (("Non-inline / unspecified", display), ("Inline", [k for k, v in fs.items() if "inline" in v["form"]])):
        if seq:
            lines += ["", label] + [fline(k, fs[k]) for k in seq]
    for hint in ("formula candidate?", "definition?", "number/condition?"):
        group = [pline(k, r, 170) for k, r in ss.items() if hint in r["hints"]]
        if group:
            lines += ["", hint] + group
    save(work / "index.json", encoded(index))
    save(work / "map.txt", "\n".join(lines))
    save(work / "draft.json", encoded(draft(case)))
    print("\n".join(overview))
    for key in (display or list(fs))[:10]:
        print(fline(key, fs[key]))
    if not fs:
        for key, r in list(ss.items())[:8]:
            print(pline(key, r, 200))
    print("See map.txt for candidates, index.json for records. Edit a copy of draft.json.")


def view(args, index):
    ss = index["sources"]
    fs = index["formulas"]
    selected = []
    for k in args.keys:
        if k in ss:
            selected.append(k)
            continue
        if k not in fs:
            raise ValueError("unknown handle " + k)
        r = fs[k]
        print(fline(k, r))
        details = {key: r[key] for key in ("source", "copies", "latex", "symbols", "flags", "alternatives", "model", "manual_reason") if key in r}
        if args.raw:
            details.update(tree=r["tree"], mathml=r["mathml"])
        print(encoded(details))
        selected += r["contexts"] + r["xref_from"]
        if args.links:
            linked, rows = concordance(index, k)
            print("Lexical hints only. Equations co-cited in these passages:", *linked)
            extra = []
            for row in rows:
                print(row["symbol"], " | passages:", *(s + "(" + kind + ")" for s, kind in row["passages"]),
                      " | same form:", *row["same_written_form"], " | variants:", *row["variants"])
                extra.extend(s for s, _ in row["passages"])
            selected += list(dict.fromkeys(extra))[:8]
    seen = set()
    for k in selected:
        pos = int(k[1:])
        for i in range(max(1, pos - args.near), min(len(ss), pos + args.near) + 1):
            x = "S" + str(i)
            if x not in seen and ss[x]["file"] == ss[k]["file"]:
                print(pline(x, ss[x], args.width))
                seen.add(x)


def search(args, index):
    matches = []
    for key, r in index["sources"].items():
        data = r["text"]
        if any(word in data for word in args.terms):
            matches.append((key, r))
    print(str(len(matches)) + " matching passages (case-sensitive, any term)")
    for key, r in matches[args.offset:args.offset + args.limit]:
        print(pline(key, r, args.width))


def verify(case, result, root=None):
    errors, warnings = check(case, result)
    for note in warnings:
        print("Review:", note)
    if errors:
        raise ValueError(" | ".join(errors[:15]))
    if root is not None:
        source = Index().scan(root)
        source["case_material"] = case
        print("Replay of generated fragments:", replay(source, result))
        for warning in source["warnings"][:5]:
            print("Review:", warning)
    print("OK: case_id and detected fields; review content, sources and task-specific rules manually.")


def main():
    app = argparse.ArgumentParser(description=__doc__)
    cmds = app.add_subparsers(dest="cmd", required=True)
    for cmd, params, desc in [
        ("scan", ("input", "work"), "index a fresh case, generate draft and locator map"),
        ("view", ("work",), "display equation / passage handles and source context"),
        ("find", ("work",), "find exact terms in passages, including inline previews"),
        ("calc", ("work", "job"), "test a calculation job or JSON list of jobs"),
        ("build", ("work", "plan", "out"), "expand evidence, validate and write result.json"),
        ("verify", ("input", "out"), "recheck existing result.json against case.json")]:
        p = cmds.add_parser(cmd, help=desc)
        for param in params:
            p.add_argument(param, type=Path)
        if cmd in ("view", "find"):
            p.add_argument("--width", type=int, default=1400 if cmd == "view" else 300)
        if cmd == "view":
            p.add_argument("keys", nargs="+")
            p.add_argument("--near", type=int, default=1)
            p.add_argument("--raw", action="store_true")
            p.add_argument("--links", action="store_true", help="show lexical leads and related forms")
        if cmd == "find":
            p.add_argument("terms", nargs="+")
            p.add_argument("--offset", type=int, default=0)
            p.add_argument("--limit", type=int, default=20)
    a = app.parse_args()
    if a.cmd == "scan":
        return scan(a)
    if a.cmd == "verify":
        return verify(casefile(a.input), read_json(a.out / "result.json"), a.input)
    index = read_json(a.work / "index.json")
    if a.cmd == "view":
        return view(a, index)
    if a.cmd == "find":
        return search(a, index)
    if a.cmd == "calc":
        job = read_json(a.job)
        data = [run(j, index["formulas"]) for j in job] if isinstance(job, list) else run(job, index["formulas"])
        print(encoded(data))
        return
    root = Path(index["input_root"])
    if a.out.resolve().is_relative_to(root.resolve()):
        raise ValueError("keep result outside input")
    case = casefile(root)
    if case != index["case_material"]:
        raise ValueError("case changed: scan anew and review handles")
    for item in index["files"]:
        if "sha256" in item:
            now = hashlib.sha256((root / item["file"]).read_bytes()).hexdigest()
            if now != item["sha256"]:
                raise ValueError("material changed: rescan " + item["file"])
    builder = Builder(index)
    result = builder.build(read_json(a.plan))
    for note in builder.warnings:
        print("Review:", note)
    verify(case, result)
    save(a.out / "result.json", encoded(result))
    print("Saved result.json, status", result.get(metadata(case)["status"], "see contract"), "referenced handles", len(builder.used))

if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        print("Cannot complete:", exc, file=sys.stderr)
        sys.exit(2)
