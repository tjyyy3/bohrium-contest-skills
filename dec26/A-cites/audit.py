"""Read, locate, compare and test small edits. All inputs stay local."""
import argparse
import json
from pathlib import Path
import sys
from anchors import build, locate, pick
from signals import norm, marks, passages, ranked, changed, revise, compare_cues, source_key, wording, markers


def js(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def ids(expr):
    for term in expr.split(","):
        a, sep, b = term.partition("-")
        if not sep:
            yield int(a)
        elif 1 <= int(a) <= int(b):
            yield from range(int(a), int(b) + 1)
        else:
            raise ValueError("expected positive ids or ascending ranges")


def show(r, tag="", width=300):
    txt = r["text"] if not width or len(r["text"]) <= width else r["text"][:width] + "…"
    ctx = (" | " + r["info"][:200]) if r["info"] else ""
    print(f"{tag}{r['id']} {locate(r)}{ctx}  {js(txt)}")


def focus(row, span):
    a, b = 0, len(row["text"])
    if span:
        a, b = map(int, span.split(":"))
        if not 0 <= a < b <= len(row["text"]):
            raise ValueError("span outside row")
    return a, b, row["text"][a:b]


def compare(data, args):
    if len(args.pair) < 2:
        raise ValueError("pair needs draft row and at least one evidence row")
    m = pick(data, args.pair[0])
    show(m, "draft ", 0)
    text = m["text"]
    a, b, part = focus(m, args.span)
    print("focus", f"@{m['start']+a}:{m['start']+b}", js(part), js(marks(part)))
    after = part
    if args.edit:
        after = revise(part, *args.edit)
        print("preview", js(text[:a] + after + text[b:]))
        print("focus after", js(after), js(marks(after)))
        print("wording [draft, edit]", js(wording(part, after)))
        print("changed cues [before, after]", js(changed(part, after)))
    for i in args.pair[1:]:
        if i == m["id"]:
            raise ValueError("a row cannot corroborate itself")
        e = pick(data, i)
        show(e, "compare ", 0)
        print("source cues", js(marks(e["text"])))
        print("wording [draft, source]", js(wording(part, e["text"])))
        print("questions", js(compare_cues(part, e["text"], source_key(e))))
        if args.edit:
            print("wording [edit, source]", js(wording(after, e["text"])))
            print("after edit", js(compare_cues(after, e["text"], source_key(e))))
    print("Even {} requires checking endpoint, population, comparison, units, polarity and version.")


def run(args):
    if bool(args.files) == bool(args.load):
        raise ValueError("supply original files OR --load index.json")
    if args.edit and not args.pair:
        raise ValueError("use --edit with --pair")
    if args.span and not (args.pair or (args.links and args.links.isdecimal())):
        raise ValueError("use --span with --pair or a single --links row")
    if args.pool and not args.links:
        raise ValueError("use --pool with --links")
    if args.limit < 1 or args.near < 0 or args.width < 0 or args.top < 1:
        raise ValueError("invalid display limits")
    data = json.loads(Path(args.load).read_text(encoding="utf-8")) if args.load else build(args.files)
    rows = data["rows"]
    for d in data["files"]:
        print(d["file"], js(d["name"]), d.get("via", "unread"), d.get("count", 0), "rows",
              "case=" + js(d["case_id"]) if "case_id" in d else "")
        if d.get("error"):
            print("ERROR", js(d["error"]))
        if d["notes"]:
            print("WARN", len(d["notes"]), js(d["notes"][:8]))
    if args.save:
        with Path(args.save).open("x", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        print("Saved local index. Keep it with private working material.")
    if args.pair:
        compare(data, args)
    elif args.links:
        pool = args.pool.split(",") if args.pool else None
        if pool and not set(pool) <= {d["file"] for d in data["files"]}:
            raise ValueError("unknown source file id")
        index = passages(rows, pool)
        for n in ids(args.links):
            r = pick(data, n)
            show(r, "draft ", args.width)
            _, _, part = focus(r, args.span)
            if args.span:
                print("query focus", args.span, js(part))
            for k, pairs in ranked(index, dict(r, text=part), args.top).items():
                print("other / unbound" if k == "?" else "key candidate [" + k + "]", len(pairs))
                for e, shared in pairs:
                    show(e, "  ", args.width)
        print("Candidates only. Check adjacent context and the actual bibliography before assigning support.")
    else:
        if args.cited:
            selected = [r["id"] for r in rows if markers(r["text"])]
            print("Possible citation markers [start,end,text] within each row. Check affiliation manually.")
        elif args.show:
            selected = [pick(data, n)["id"] for n in ids(args.show)]
        elif args.find:
            terms = [norm(t) for t in args.find]
            selected = [r["id"] for r in rows if all(t in norm(r["text"] + " " + r["info"] + " " + r["at"]) for t in terms)]
        else:
            selected = list(range(1, len(rows) + 1))
        print("matched", len(selected), "showing", min(len(selected), args.limit), "plus neighbors")
        seen = set()
        for n in selected[:args.limit]:
            for j in range(max(1, n - args.near), min(len(rows), n + args.near) + 1):
                if j not in seen and pick(data, j)["file"] == pick(data, n)["file"]:
                    show(pick(data, j), "* " if j in selected else "  ", args.width)
                    if args.cited and j in selected:
                        print("  spans", js(markers(pick(data, j)["text"])))
                    seen.add(j)
    return 2 if not rows else (1 if any(d.get("error") or d["notes"] for d in data["files"]) else 0)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("files", nargs="*", help="ordered UTF-8 JSON/JSONL/plain files or PDFs")
    p.add_argument("-o", "--save", metavar="NEW_INDEX", help="write private working index once")
    p.add_argument("-i", "--load", metavar="INDEX", help="reuse our local index")
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--cited", action="store_true", help="navigate possible bracket and author-year citations")
    modes.add_argument("--show", metavar="IDS", help="row numbers e.g. 1,4-7")
    modes.add_argument("--find", nargs="+", metavar="TERM", help="all literal terms in text, path or context")
    modes.add_argument("--links", metavar="IDS", help="look up bracket keys and surface related passages")
    modes.add_argument("--pair", type=int, nargs="+", metavar="ID", help="draft row followed by one or more source rows")
    p.add_argument("--pool", help="limit link search to selected source files e.g. F2,F3")
    p.add_argument("--span", help="focus within a draft row for --pair or --links, e.g. 0:18")
    p.add_argument("--edit", nargs=2, metavar=("OLD", "NEW"), help="try a literal local change in focus")
    p.add_argument("--top", type=int, default=3, help="candidates per key")
    p.add_argument("--near", type=int, default=0, help="read adjacent rows for show/find")
    p.add_argument("--limit", type=int, default=20, help="matched rows in show/find")
    p.add_argument("--width", type=int, default=300, help="characters of each row, 0 for full text")
    try:
        return run(p.parse_args())
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print("Cannot complete:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
