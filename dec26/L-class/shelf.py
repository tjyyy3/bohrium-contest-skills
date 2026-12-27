#!/usr/bin/env python3
"""shelf.py: scan / apply / verify / restore for an offline research library (stdlib only)."""
import unicodedata
import argparse, collections, hashlib, importlib.util, json, os, re, stat, sys
from pathlib import Path, PurePosixPath

HEX = re.compile(r"[0-9a-f]{64}")
DONE = ("created", "existing_verified")


class Fail(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def linked(path):
    if not os.path.lexists(path):
        return False
    st = os.lstat(path)
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 1024)


def unique(rows, label):
    if not isinstance(rows, list):
        raise Fail(f"{label}: expected list")
    keyed = {}
    for row in rows:
        i = row.get("id") if isinstance(row, dict) else None
        if not isinstance(i, str) or not i or i in keyed:
            raise Fail(f"{label}: missing or duplicate id {i!r}")
        keyed[i] = row
    return keyed


def folder_to_create(arg, forbidden):
    path = Path(arg).absolute()
    if any(linked(q) for q in (path, *path.parents)):
        raise Fail("output path crosses a link")
    if any(overlap(path.resolve(), base) for base in forbidden):
        raise Fail("overlapping input or output roots")
    return base_dir(path, create=True)


def rel_parts(rel):
    """Return path parts for a canonical POSIX relative path, else None."""
    if not isinstance(rel, str) or not rel or "\\" in rel or "\x00" in rel or rel.startswith("/") \
            or re.match(r"^[A-Za-z]:", rel):
        return None
    parts = PurePosixPath(rel).parts
    if any(p in ("", ".", "..") for p in parts) or "/".join(parts) != rel:
        return None
    if os.name == "nt" and any(":" in t or t.endswith((".", " ")) for t in parts):
        return None
    return parts


def safe_path(base, rel):
    parts = rel_parts(rel)
    if parts is None:
        raise Fail(f"unsafe relative path: {rel!r}")
    cur = base
    for p in parts:
        cur = cur / p
        if linked(cur):
            raise Fail(f"symlink in path: {rel!r}")
    return cur


def base_dir(arg, create=False):
    p = Path(arg)
    if linked(p):
        raise Fail(f"directory must not be a symlink: {arg}")
    if create:
        p.mkdir(parents=True, exist_ok=True)
    if not p.is_dir():
        raise Fail(f"not a directory: {arg}")
    return p.resolve()


def overlap(a, b):
    return a == b or a in b.parents or b in a.parents


def read_file(p):
    fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            raise Fail(f"not a regular file: {p}")
        return fh.read()


def load(p):
    try:
        return json.loads(read_file(p).decode("utf-8"))
    except (OSError, ValueError) as e:
        raise Fail(f"cannot read JSON {p}: {e}")


def put(base, target, data):
    """Exclusive create; an existing identical regular file is accepted, never changed."""
    cur = base
    for p in target.relative_to(base).parts[:-1]:
        cur = cur / p
        try:
            cur.mkdir()
        except FileExistsError:
            pass
        if linked(cur) or not cur.is_dir():
            raise Fail(f"parent is not a plain directory: {cur}")
    if os.path.lexists(target):
        if linked(target) or sha(read_file(target)) != sha(data):
            raise Fail(f"destination exists with different content: {target}")
        return "existing_verified"
    with open(target, "xb") as fh:
        fh.write(data)
    if sha(read_file(target)) != sha(data):
        raise Fail(f"written copy hash mismatch: {target}")
    return "created"


def dumps(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def report(base, name, obj):
    """Write a report; on conflict save it under a content-addressed alternate name."""
    data = dumps(obj)
    try:
        put(base, base / name, data)
        return base / name
    except (Fail, OSError):
        alt = base / f"{Path(name).stem}.{sha(data)[:12]}.json"
        put(base, alt, data)
        print(f"warning: {name} exists with other content; report saved as {alt.name}", file=sys.stderr)
        return alt


def index_scan(doc):
    files = doc.get("files") if isinstance(doc, dict) else None
    if not isinstance(files, list):
        raise Fail("scan.json: 'files' must be a list")
    out = {}
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("id"), str) or f["id"] in out \
                or rel_parts(f.get("path")) is None:
            raise Fail(f"scan.json: invalid entry {f.get('id') if isinstance(f, dict) else f!r}")
        out[f["id"]] = f
    return out


def row(i, source=None, dest=None, before=None):
    return {"id": i, "source": source, "dest": dest, "sha256_before": before,
            "sha256_after": None, "result": "failed", "reason": ""}


def cmd_scan(a):
    root = base_dir(a.root)
    work = folder_to_create(a.work, [root])
    if overlap(root, work):
        raise Fail("ROOT and WORK must not overlap")
    src = Path(__file__).resolve().with_name("scan.py")
    if not src.is_file():
        raise Fail("scan.py not found next to shelf.py")
    spec = importlib.util.spec_from_file_location("shelf_scan", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    result = mod.scan(root)
    index_scan(result)
    put(work, work / "scan.json", dumps(result))
    print(f"wrote {work / 'scan.json'} ({len(result['files'])} files)")
    return 0


def apply_one(d, files, seen, dests, root, lib):
    r = row(d.get("id") if isinstance(d, dict) else None)
    try:
        if not isinstance(d, dict) or not isinstance(d.get("id"), str) or d["id"] not in files:
            raise Fail("plan row id not in scan")
        if d["id"] in seen:
            raise Fail("duplicate plan row for id")
        seen.add(d["id"])
        f = files[d["id"]]
        r.update(source=f["path"], sha256_before=f.get("sha256"))
        if d.get("path") != f["path"] or d.get("sha256") != f.get("sha256"):
            raise Fail("plan path/sha256 differ from scan")
        if d.get("access") != "copy":
            r.update(result="unauthorized", reason=f"access={d.get('access')!r}; not copied")
            return r
        if f.get("status") not in ("ok", "partial") or not HEX.fullmatch(str(f.get("sha256"))):
            raise Fail("source status or hash does not allow copying")
        dest = d.get("dest")
        if rel_parts(dest) is None:
            raise Fail("dest missing or unsafe")
        if dest.casefold() in dests:
            raise Fail("dest already used by another document")
        dests.add(dest.casefold())
        r["dest"] = "library/" + dest
        data = read_file(safe_path(root, f["path"]))
        if sha(data) != f["sha256"]:
            raise Fail("source changed since scan")
        r.update(result=put(lib, safe_path(lib, dest), data), sha256_after=sha(data), reason="hash verified")
    except (Fail, OSError) as e:
        r.update(result="failed", reason=str(e))
    return r


def validate_access(work, files, plan):
    rules = unique(load(safe_path(work, "choices.json")).get("documents", []), "choices")
    if set(plan) != set(files) or not set(rules) <= set(files):
        raise Fail("plan or choice IDs differ from inventory")
    seen = set()
    for i, d in plan.items():
        f = files[i]
        if d.get("path") != f["path"] or d.get("sha256") != f.get("sha256"):
            raise Fail(f"{i}: plan disagrees with inventory")
        if d.get("access") != "copy":
            if d.get("dest") is not None:
                raise Fail(f"{i}: non-copy has destination")
            continue
        if rules.get(i, {}).get("access") != "copy" or f["status"] not in ("ok", "partial"):
            raise Fail(f"{i}: no explicit copy permission or unreadable")
        dest = d.get("dest")
        if rel_parts(dest) is None or not HEX.fullmatch(str(f.get("sha256"))):
            raise Fail(f"{i}: invalid destination or digest")
        canonical = unicodedata.normalize("NFC", dest).casefold()
        if canonical in seen:
            raise Fail(f"{i}: colliding destination")
        seen.add(canonical)


def cmd_apply(a):
    root, work = base_dir(a.root), base_dir(a.work)
    out = folder_to_create(a.out, [root, work])
    if overlap(root, out) or overlap(work, out):
        raise Fail("OUT must not overlap ROOT or WORK")
    files = index_scan(load(safe_path(work, "scan.json")))
    docs = load(safe_path(work, "plan.json")).get("documents")
    if not isinstance(docs, list):
        raise Fail("plan.json: 'documents' must be a list")
    validate_access(work, files, unique(docs, "plan"))
    lib = out / "library"
    if linked(lib):
        raise Fail("OUT/library must not be a symlink")
    lib.mkdir(exist_ok=True)
    seen, dests = set(), set()
    ops = [apply_one(d, files, seen, dests, root, lib) for d in docs]
    for i in sorted(set(files) - seen):
        ops.append(dict(row(i, files[i]["path"], None, files[i].get("sha256")), reason="no plan row"))
    summary = dict(collections.Counter(o["result"] for o in ops))
    print(f"wrote {report(out, 'operations.json', {'operations': ops, 'summary': summary})}: {summary}")
    return 1 if summary.get("failed") else 0


def cmd_verify(a):
    root, work, out = base_dir(a.root), base_dir(a.work), base_dir(a.out)
    if overlap(root, work) or overlap(root, out) or overlap(work, out):
        raise Fail("ROOT, WORK and OUT must not overlap")
    problems = []
    files = index_scan(load(safe_path(work, "scan.json")))
    plan = unique(load(safe_path(work, "plan.json")).get("documents"), "plan")
    validate_access(work, files, plan)
    journal = load(safe_path(out, "operations.json"))
    ops = unique(journal.get("operations"), "operations")
    if set(ops) != set(files):
        raise Fail("operation coverage differs from scan")
    if dict(collections.Counter(o.get("result") for o in ops.values())) != journal.get("summary"):
        raise Fail("summary disagrees with operation rows")
    checked = 0
    for i, f in files.items():
        d, o = plan[i], ops[i]
        try:
            expected = f.get("sha256")
            if o.get("source") != f["path"] or o.get("sha256_before") != expected:
                raise Fail("operation source disagrees with inventory")
            if d.get("access") != "copy":
                if o.get("result") != "unauthorized" or o.get("dest") is not None or o.get("sha256_after") is not None:
                    raise Fail("non-copy entry has an inconsistent operation")
                continue
            if o.get("result") not in DONE or o.get("dest") != "library/" + d["dest"] or o.get("sha256_after") != expected:
                raise Fail("copy and receipt disagree")
            if sha(read_file(safe_path(root, f["path"]))) != expected:
                raise Fail("source changed since scan")
            if sha(read_file(safe_path(out, o["dest"]))) != expected:
                raise Fail("library copy hash mismatch")
            checked += 1
        except (Fail, OSError) as exc:
            problems.append({"id": i, "reason": str(exc)})
    print(json.dumps(dict(ok=not problems, checked=checked, inventory=len(files), problems=problems), ensure_ascii=False))
    return 1 if problems else 0


def cmd_restore(a):
    out = base_dir(a.out)
    new = folder_to_create(a.new, [out])
    if overlap(out, new):
        raise Fail("NEW must not overlap OUT")
    operations = unique(load(safe_path(out, "operations.json")).get("operations"), "restore log")
    accepted = {o["id"]: o for o in operations.values()
                if isinstance(o, dict) and o.get("result") in DONE and isinstance(o.get("id"), str)}
    reqs = load(Path(a.request)).get("requests")
    if not isinstance(reqs, list):
        raise Fail("REQUEST: 'requests' must be a list")
    ops, seen = [], set()
    for q in reqs:
        r = row(q.get("id") if isinstance(q, dict) else None)
        try:
            if not isinstance(q, dict) or q.get("authorized") is not True:
                r.update(result="unauthorized", reason="authorized is not true")
            elif q.get("id") in seen:
                raise Fail("duplicate request id")
            else:
                seen.add(q.get("id"))
                o = accepted.get(q.get("id"))
                if not o or not HEX.fullmatch(str(q.get("sha256"))) or q["sha256"] != o.get("sha256_after"):
                    raise Fail("no accepted copy with this id and full sha256")
                if not str(o.get("dest")).startswith("library/"):
                    raise Fail("accepted dest outside library")
                r.update(source=o["dest"], dest=o["source"], sha256_before=q["sha256"])
                data = read_file(safe_path(out, o["dest"]))
                if sha(data) != q["sha256"]:
                    raise Fail("library copy hash mismatch")
                r.update(result=put(new, safe_path(new, o["source"]), data), sha256_after=sha(data),
                         reason="hash verified")
        except (Fail, OSError) as e:
            r.update(result="failed", reason=str(e))
        ops.append(r)
    summary = dict(collections.Counter(o["result"] for o in ops))
    print(f"wrote {report(new, 'restore-operations.json', {'operations': ops, 'summary': summary})}: {summary}")
    return 1 if summary.get("failed") else 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="shelf.py", description="Offline research library shelf tool")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, args in (("scan", "root work"), ("apply", "root work out"),
                       ("verify", "root work out"), ("restore", "out request new")):
        sp = sub.add_parser(name)
        for arg in args.split():
            sp.add_argument(arg, metavar=arg.upper())
    a = p.parse_args(argv)
    try:
        return {"scan": cmd_scan, "apply": cmd_apply, "verify": cmd_verify, "restore": cmd_restore}[a.cmd](a)
    except (Fail, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
