#!/usr/bin/env python3
"""handover.py ROOT WORK OUT NEW: 先运行 shelf.py verify，通过后在全新 NEW 中写四个 TSV 交接表（仅标准库）。
单元格编码: \\ \t \n \r 写作 \\\\ \\t \\n \\r，其他控制符与方向控制符写作 \\uXXXX；
以 = + - @ ' 或全角等号/加号/减号/@ 开头的值前加一个 '。列表与对象写成 JSON，tags/aliases 与对应 *_state 列按下标一一对应。"""
import csv, json, subprocess, sys, unicodedata
from pathlib import Path
from shelf import Fail, base_dir, linked, load, overlap, safe_path, unique

META = ("title", "author", "year", "journal", "doi", "version", "kind", "topic")
INV = ["id", "access", "requested_access", "status", "source", "size", "sha256_before", "dest", "sha256_after",
       "result", "reason", "duplicate_of", "archive_topic_dir", "archive_kind_dir", "name_basis"] \
    + [x for k in META for x in (k, k + "_state")] + ["tags", "tags_state", "aliases", "aliases_state", "groups", "issues"]
EVD = "id field source_id line_start line_end cross_source source_status quote context attests".split()
REL = "group_id type label size flags conflict id access result".split()
QRY = ("query_id query_text query_status conflict_groups hit_id path field match state source line value "
       "more_lines hit_conflict_groups").split()
ESC = {"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"}
FORM = frozenset("=+-@'＝＋－＠")
BIDI = frozenset("\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
SHELF = Path(__file__).resolve().with_name("shelf.py")


def cell(v):
    if v is None or v == [] or v == {}:
        return ""
    if isinstance(v, bool):
        s = "true" if v else "false"
    elif isinstance(v, (int, float, str)):
        s = str(v)
    else:
        s = json.dumps(v, ensure_ascii=False, sort_keys=True)
    s = "".join(ESC.get(c) or (f"\\u{ord(c):04x}" if c in BIDI or unicodedata.category(c) in ("Cc", "Zl", "Zp")
                               else c) for c in s)
    return "'" + s if s[:1] in FORM or s.lstrip()[:1] in FORM else s


def write(path, fields, rows):
    cells = []
    for r in rows:
        if not set(r) <= set(fields):
            raise Fail(f"{path.name}: unexpected columns {sorted(set(r) - set(fields))}")
        cells.append({k: cell(r.get(k)) for k in fields})
    with open(path, "x", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fields, dialect="excel-tab")
        w.writeheader()
        w.writerows(cells)
    with open(path, encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh, dialect="excel-tab")
        back = list(rd)
        if rd.fieldnames != fields or back != cells:
            raise Fail(f"{path.name}: read-back differs from written rows")
    return back


def meta(d):
    md, out = d.get("metadata") or {}, {}
    for k in META:
        if isinstance(md.get(k), dict):
            out[k], out[k + "_state"] = md[k].get("value"), md[k].get("state")
    for k in ("tags", "aliases"):
        items = [x for x in md.get(k) or [] if isinstance(x, dict)]
        out[k], out[k + "_state"] = [x.get("value") for x in items], [x.get("state") for x in items]
    return out


def mentions(v, ids):
    if isinstance(v, str):
        return v in ids
    if isinstance(v, dict):
        v = list(v.values())
    return isinstance(v, list) and any(mentions(x, ids) for x in v)


def verify(root, work, out):
    p = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SHELF), "verify",
                        *(str(Path(x).absolute()) for x in (root, work, out))], stdin=subprocess.DEVNULL, capture_output=True)
    try:
        rep = json.loads(p.stdout.decode("utf-8"))
    except ValueError:
        rep = None
    if p.returncode or not isinstance(rep, dict) or rep.get("ok") is not True or rep.get("problems"):
        sys.stderr.write(p.stderr.decode("utf-8", "replace"))
        raise Fail(f"shelf.py verify did not pass: {p.stdout.decode('utf-8', 'replace').strip()[:500]}")
    return rep


def main():
    if len(sys.argv) != 5:
        raise Fail("usage: python handover.py ROOT WORK OUT NEW")
    root, work, out, new = sys.argv[1:]
    rep = verify(root, work, out)
    rootd, workd, outd = base_dir(root), base_dir(work), base_dir(out)
    np = Path(new).absolute()
    if ".." in np.parts or any(linked(q) for q in (np, *np.parents)):
        raise Fail("NEW must not contain '..' or cross a link")
    if any(overlap(np.resolve(), b) for b in (rootd, workd, outd, outd / "library")):
        raise Fail("NEW overlaps ROOT, WORK, OUT or the library")
    if np.exists() or np.is_symlink():
        raise Fail("NEW must not exist")
    plan = load(safe_path(workd, "plan.json"))
    docs = unique(plan.get("documents"), "plan")
    ops = unique(load(safe_path(outd, "operations.json")).get("operations"), "operations")
    qs = list(unique(plan.get("queries", []), "queries").values())
    if set(docs) != set(ops) or rep.get("inventory") != len(docs):
        raise Fail("plan, operations and verify inventory disagree")
    for i, d in docs.items():
        if ops[i].get("source") != d.get("path") or ops[i].get("sha256_before") != d.get("sha256"):
            raise Fail(f"{i}: operation source or hash disagrees with plan")
    dset = {i for i, d in docs.items() if d.get("access") == "deny"}
    g_doc, cg_doc, rel = {}, {}, []
    for group in plan.get("groups", []):
        gid = group["id"]
        members = group["members"]
        if any(i in dset or i not in docs for i in members):
            raise Fail("group contains denied or unknown IDs")
        flags = group.get("flags", [])
        conflict = any(flag.endswith("conflict") for flag in flags)
        for i in members:
            g_doc.setdefault(i, []).append(gid)
            if conflict:
                cg_doc.setdefault(i, []).append(gid)
            rel.append(dict(group_id=gid, type=group["type"], label=group.get("label"),
                            size=len(members), flags=flags, conflict=conflict,
                            id=i, access=docs[i]["access"], result=ops[i]["result"]))

    inv, evd, qry = [], [], []
    for i, d in docs.items():
        o = ops[i]
        if i in dset:
            inv.append({"id": i, "access": "deny", "result": o.get("result")})
            continue
        a, dupof = d.get("archive") or {}, d.get("duplicate_of")
        issues = [x for x in d.get("issues") or [] if not mentions(x, dset)]
        inv.append(dict(id=i, access=d.get("access"), requested_access=d.get("requested_access"), status=d.get("status"),
                        source=o.get("source"), size=d.get("size"), sha256_before=o.get("sha256_before"), dest=o.get("dest"),
                        sha256_after=o.get("sha256_after"), result=o.get("result"), reason=o.get("reason"),
                        duplicate_of=None if dupof in dset else dupof, archive_topic_dir=a.get("topic_dir"),
                        archive_kind_dir=a.get("kind_dir"), name_basis=a.get("name_basis"), groups=g_doc.get(i),
                        issues=issues, **meta(d)))
        for e in d.get("evidence") or []:
            if isinstance(e, dict) and e.get("source_id") not in dset:
                evd.append(dict({k: e.get(k) for k in EVD if k != "id"}, id=i))
    for q in qs:
        hits = [h for h in q.get("hits") or [] if isinstance(h, dict) and h.get("id") in docs and h.get("id") not in dset]
        ids = sorted({h["id"] for h in hits})
        status = "invalid" if q.get("status") == "invalid" else ("miss" if not ids else "unique" if len(ids) == 1 else "ambiguous")
        base = dict(query_id=q["id"], query_text=q.get("text"), query_status=status,
                    conflict_groups=sorted({x for i in ids for x in cg_doc.get(i, [])}))
        qry += [base] if not hits else [dict(base, hit_id=h["id"], path=h.get("path"), field=h.get("field"),
                                             match=h.get("match"), state=h.get("state"), source=h.get("source"),
                                             line=h.get("line"), value=h.get("value", h.get("quote")),
                                             more_lines=h.get("more_lines"), hit_conflict_groups=cg_doc.get(h["id"]))
                                        for h in hits]

    np.mkdir()
    if linked(np) or not np.is_dir():
        raise Fail("NEW changed while being created")
    back = {n: write(np / n, f, r) for n, f, r in (("inventory.tsv", INV, inv), ("evidence.tsv", EVD, evd),
                                                   ("relations.tsv", REL, rel), ("queries.tsv", QRY, qry))}
    cdeny = {cell(i) for i in dset}
    if [r["id"] for r in back["inventory.tsv"]] != [cell(i) for i in docs]:
        raise Fail("inventory.tsv IDs differ from plan")
    if any(r["id"] in cdeny and any(r[k] for k in INV if k not in ("id", "access", "result")) for r in back["inventory.tsv"]):
        raise Fail("inventory.tsv exposes deny content")
    known = {cell(i) for i in docs}
    if any(r["id"] in cdeny or r["id"] not in known for n in ("evidence.tsv", "relations.tsv") for r in back[n]) \
            or any(r["hit_id"] in cdeny for r in back["queries.tsv"]):
        raise Fail("deny or unknown ID in evidence, relations or queries")
    if {r["query_id"] for r in back["queries.tsv"]} != {cell(q["id"]) for q in qs}:
        raise Fail("queries.tsv does not cover every query")
    print(json.dumps({n: len(r) for n, r in back.items()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Fail, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"handover.py: {e}", file=sys.stderr)
        sys.exit(1)
