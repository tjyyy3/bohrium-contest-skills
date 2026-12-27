#!/usr/bin/env python3
"""catalog.py WORK: 读取 WORK/scan.json 与 WORK/choices.json，独占创建 WORK/plan.json。仅用标准库，不联网，不执行输入内容。"""
import sys, json, re, bisect, unicodedata
from pathlib import Path, PurePosixPath

PLAN_VERSION = 1
STATUSES = ("ok", "partial", "empty", "restricted", "opaque", "error")
READABLE = ("ok", "partial")
ACCESS = ("copy", "review", "deny")
FACT_FIELDS = ("title", "author", "year", "journal", "doi", "version")
TICKET_FIELDS = ("kind", "topic", "tags", "aliases")
SCALAR = FACT_FIELDS + ("kind", "topic")
LISTS = ("tags", "aliases")
EV_FIELDS = set(FACT_FIELDS + TICKET_FIELDS)
KNOWN_KEYS = set(SCALAR + LISTS + ("id", "access", "evidence"))
PLACEHOLDERS = ("unknown", "unk", "n/a", "na", "none", "null", "?", "??", "tbd", "todo", "待核", "待定", "未知", "不详", "无", "待确认", "待查")
RESERVED = ({"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {f"COM{i}" for i in range(10)}
            | {f"LPT{i}" for i in range(10)} | {"COM¹", "COM²", "COM³", "LPT¹", "LPT²", "LPT³"})
ATTACH_TOKENS = ("supp", "suppl", "supplement", "supplementary", "si", "appendix", "attachment", "annex", "data", "figures", "附件", "附录", "补充材料")
ATTACH_KINDS = ("attachment", "supplement", "appendix", "附件", "附录", "补充材料")
STEM_LIMIT, DIR_LIMIT, AUTHOR_LIMIT, QUOTE_LIMIT, TEXT_HITS = 60, 40, 24, 200, 5
MATCH_RANK = {"exact": 0, "normalized": 1, "raw": 2, "contains": 3}
USAGE = "用法: python catalog.py WORK"


def emit(stream, msg):
    try:
        stream.write(msg + "\n")
    except UnicodeEncodeError:
        stream.write(msg.encode("ascii", "backslashreplace").decode("ascii") + "\n")


def die(msg, code=2):
    emit(sys.stderr, "catalog.py: " + msg)
    sys.exit(code)


def no_dup_keys(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"重复的 JSON 键: {k!r}")
        out[k] = v
    return out


def load(p):
    try:
        raw = p.read_bytes()
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=no_dup_keys)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        die(f"无法读取 {p.name}: {e}")
    if not isinstance(obj, dict):
        die(f"{p.name} 根必须是对象")
    return obj


def nfc(s):
    return unicodedata.normalize("NFC", s)


def norm(s):
    return nfc(nfc(re.sub(r"\s+", "", s)).casefold())


PH_SET = {norm(x) for x in PLACEHOLDERS}


def is_placeholder(s):
    return norm(s) in PH_SET or not norm(s)


def norm_doi(s):
    s = nfc(s).strip()
    s = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.I)
    return s.casefold()


def fkey(s):
    return nfc(nfc(s).casefold())


def slug(s, limit):
    s = "".join(ch for ch in nfc(s) if unicodedata.category(ch)[0] != "C")
    s = re.sub(r'[\\/:*?"<>|]', "_", s)
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"_+", "_", s).strip("._ ")
    s = nfc(s[:limit]).rstrip("._ ")
    if not s:
        s = "item"
    if s.split(".")[0].upper() in RESERVED:
        s = "_" + s
    return s


def ext_of(path):
    e = re.sub(r"[^0-9A-Za-z]", "", PurePosixPath(path).suffix).lower()[:10]
    return "." + e if e else ""


def sval(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return nfc(v).strip()
    return None


def split_lines(text):
    return [ln[:-1] if ln.endswith("\r") else ln for ln in text.split("\n")] if text else []


def main():
    if len(sys.argv) == 2 and sys.argv[1] in ("-h", "--help"):
        emit(sys.stdout, USAGE)
        return 0
    if len(sys.argv) != 2:
        die("参数数量错误。" + USAGE)
    work = Path(sys.argv[1])
    if not work.is_dir():
        die(f"WORK 不是目录: {work}")
    scan_p, ch_p, out_p = work / "scan.json", work / "choices.json", work / "plan.json"
    for p in (scan_p, ch_p):
        if not p.is_file():
            die(f"WORK 下缺少 {p.name}")
    scan, choices = load(scan_p), load(ch_p)
    errs = []

    files = scan.get("files")
    if not isinstance(files, list):
        die("scan.json 缺少 files 列表")
    by_id = {}
    for i, f in enumerate(files):
        if not isinstance(f, dict):
            errs.append(f"scan.files[{i}] 不是对象"); continue
        fid = f.get("id")
        if not isinstance(fid, str) or not fid.strip():
            errs.append(f"scan.files[{i}] id 无效"); continue
        if fid in by_id:
            errs.append(f"scan 中重复的 id: {fid}"); continue
        p = f.get("path")
        if (not isinstance(p, str) or not p or p.startswith("/") or re.match(r"^[A-Za-z]:", p)
                or any(x in ("", ".", "..") for x in p.split("/"))):
            errs.append(f"scan {fid} path 不是受控 POSIX 相对路径: {p!r}"); continue
        if f.get("status") not in STATUSES:
            errs.append(f"scan {fid} status 未知: {f.get('status')!r}"); continue
        sha = f.get("sha256")
        if sha is not None and not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)):
            errs.append(f"scan {fid} sha256 格式无效"); continue
        if not isinstance(f.get("text", ""), str):
            errs.append(f"scan {fid} text 不是字符串"); continue
        by_id[fid] = f

    docs_c = choices.get("documents", [])
    queries = choices.get("queries", [])
    if not isinstance(docs_c, list):
        errs.append("choices.documents 不是列表"); docs_c = []
    if not isinstance(queries, list):
        errs.append("choices.queries 不是列表"); queries = []
    cmap = {}
    for i, d in enumerate(docs_c):
        if not isinstance(d, dict):
            errs.append(f"choices.documents[{i}] 不是对象"); continue
        did = d.get("id")
        if not isinstance(did, str) or not did:
            errs.append(f"choices.documents[{i}] 缺少 id"); continue
        if did in cmap:
            errs.append(f"choices 中重复的 id: {did}"); continue
        if did not in by_id:
            errs.append(f"choices 中的孤立 id（scan 无此项）: {did}"); continue
        a = d.get("access")
        if "access" in d and a not in ACCESS:
            errs.append(f"choices {did} access 无效: {a!r}（允许 copy/review/deny）")
        ev = d.get("evidence", [])
        if isinstance(ev, list):
            for j, e in enumerate(ev):
                if isinstance(e, dict) and (not isinstance(e.get("source_id"), str) or e["source_id"] not in by_id):
                    errs.append(f"choices {did} evidence[{j}] source_id 不存在: {e.get('source_id')!r}")
        cmap[did] = d
    qids = set()
    for i, q in enumerate(queries):
        if not isinstance(q, dict):
            errs.append(f"choices.queries[{i}] 不是对象"); continue
        unknown = set(q) - {"id", "text"}
        if unknown:
            errs.append(f"choices.queries[{i}] 未知字段: {sorted(unknown)}")
        qid = q.get("id")
        if not isinstance(qid, str) or not qid:
            errs.append(f"choices.queries[{i}] 缺少 id"); continue
        if qid in qids:
            errs.append(f"重复的 query id: {qid}")
        qids.add(qid)
    if errs:
        die("输入校验失败:\n  " + "\n  ".join(errs))

    order = sorted(by_id)
    amap = {fid: (cmap[fid].get("access") or "review") if fid in cmap else "review" for fid in order}
    line_cache, idx_cache = {}, {}

    def lines_of(fid):
        if fid not in line_cache:
            f = by_id[fid]
            line_cache[fid] = split_lines(f.get("text") or "") if f["status"] in READABLE else []
        return line_cache[fid]

    def locate(fid, quote):
        if fid not in idx_cache:
            starts, parts, pos = [], [], 0
            for ln in lines_of(fid):
                starts.append(pos); n = norm(ln); parts.append(n); pos += len(n)
            idx_cache[fid] = ("".join(parts), starts)
        s, starts = idx_cache[fid]
        q = norm(quote)
        res = []
        if not q:
            return res
        i = s.find(q)
        while i != -1 and len(res) < 20:
            a = bisect.bisect_right(starts, i) - 1
            b = bisect.bisect_right(starts, i + len(q) - 1) - 1
            res.append((a + 1, b + 1))
            i = s.find(q, i + 1)
        return res

    docs, docs_by_id, used, top_canon, sub_canon = [], {}, set(), {}, {}
    for fid in order:
        f = by_id[fid]
        st, sha, path = f["status"], f.get("sha256"), f["path"]
        issues = []
        c = cmap.get(fid)
        if c is None:
            issues.append({"code": "no_ticket_entry"})
            c = {}
        extra = sorted(k for k in c if k not in KNOWN_KEYS)
        if extra:
            issues.append({"code": "ignored_fields", "fields": extra})
        vals = {}
        for k in SCALAR:
            v = c.get(k)
            if v is None:
                continue
            s = sval(v)
            if s is None:
                issues.append({"code": "invalid_type", "field": k}); continue
            if is_placeholder(s):
                issues.append({"code": "placeholder_value", "field": k, "declared": s}); continue
            if k == "year" and not re.fullmatch(r"\d{4}", s):
                issues.append({"code": "year_format", "declared": s})
            vals[k] = s
        for k in LISTS:
            v = c.get(k)
            if v is None:
                continue
            if not isinstance(v, list):
                issues.append({"code": "invalid_type", "field": k}); continue
            items, seen = [], set()
            for x in v:
                s = sval(x) if isinstance(x, str) else None
                if not s or is_placeholder(s):
                    issues.append({"code": "invalid_list_item", "field": k}); continue
                if norm(s) not in seen:
                    seen.add(norm(s)); items.append(s)
            vals[k] = items

        attested = {k: set() for k in EV_FIELDS}
        ev_out = []
        ev = c.get("evidence", [])
        if not isinstance(ev, list):
            issues.append({"code": "invalid_type", "field": "evidence"}); ev = []
        for j, e in enumerate(ev):
            ref = f"evidence[{j}]"
            if not isinstance(e, dict):
                issues.append({"code": "evidence_invalid", "ref": ref}); continue
            field, src, quote = e.get("field"), e.get("source_id"), e.get("quote")
            if not isinstance(field, str) or field not in EV_FIELDS:
                issues.append({"code": "evidence_bad_field", "ref": ref, "field": field}); continue
            if not isinstance(quote, str) or not quote.strip():
                issues.append({"code": "evidence_empty_quote", "ref": ref, "field": field}); continue
            sf = by_id[src]
            if sf["status"] not in READABLE:
                issues.append({"code": "evidence_source_unreadable", "ref": ref, "source_id": src, "status": sf["status"]}); continue
            if amap[src] == "deny" or amap[fid] == "deny":
                issues.append({"code": "evidence_source_denied", "ref": ref, "source_id": src}); continue
            locs = locate(src, quote)
            if not locs:
                issues.append({"code": "evidence_not_found", "ref": ref, "field": field, "source_id": src}); continue
            if len(locs) > 1:
                issues.append({"code": "evidence_ambiguous", "ref": ref, "field": field, "source_id": src,
                               "lines": [list(x) for x in locs]}); continue
            if field not in vals or not vals[field]:
                issues.append({"code": "evidence_without_value", "ref": ref, "field": field}); continue
            nq = norm(quote)
            if field in LISTS:
                matched = [it for it in vals[field] if norm(it) in nq]
            else:
                target = norm_doi(vals[field]) if field == "doi" else vals[field]
                matched = [vals[field]] if norm(target) in nq else []
            if not matched:
                issues.append({"code": "evidence_value_mismatch", "ref": ref, "field": field, "source_id": src}); continue
            a, b = locs[0]
            ctx = "\n".join(lines_of(src)[a - 1:b])[:QUOTE_LIMIT * 2]
            ev_out.append({"field": field, "source_id": src, "quote": quote, "line_start": a, "line_end": b,
                           "context": ctx, "cross_source": src != fid, "source_status": sf["status"],
                           "attests": matched})
            attested[field].update(norm(m) for m in matched)

        md = {}
        for k in SCALAR:
            if k in vals:
                ok = norm(vals[k]) in attested[k]
                state = "verified" if ok else ("ticket_assigned" if k in TICKET_FIELDS else "unverified")
                md[k] = {"value": vals[k], "state": state}
            else:
                md[k] = {"value": None, "state": "absent"}
        for k in LISTS:
            md[k] = [{"value": it, "state": "verified" if norm(it) in attested[k] else "ticket_assigned"}
                     for it in vals.get(k, [])]
        unver = [k for k in FACT_FIELDS if md[k]["state"] == "unverified"]
        if unver:
            issues.append({"code": "unverified_fields", "fields": unver})
        if st != "ok":
            issues.append({"code": "content_status", "status": st})
        if sha is None:
            issues.append({"code": "no_hash"})

        topic, kind = vals.get("topic"), vals.get("kind")
        tdir = slug(topic, DIR_LIMIT) if topic else "unclassified"
        tdir = top_canon.setdefault(fkey(tdir), tdir)
        kdir = slug(kind, DIR_LIMIT) if kind else "unknown-kind"
        kdir = sub_canon.setdefault((tdir, fkey(kdir)), kdir)
        if md["title"]["state"] == "verified":
            parts = []
            if md["year"]["state"] == "verified" and re.fullmatch(r"\d{4}", vals["year"]):
                parts.append(vals["year"])
            if md["author"]["state"] == "verified":
                parts.append(slug(vals["author"], AUTHOR_LIMIT))
            parts.append(vals["title"])
            stem, basis = slug("_".join(parts), STEM_LIMIT), "verified_title"
        else:
            stem = slug(PurePosixPath(path).stem, max(8, STEM_LIMIT - len(fid) - 1)) + "_" + slug(fid, 20)
            basis = "original_filename_id"
        ext = ext_of(path)

        requested = c.get("access")
        access = amap[fid]
        dest = None
        if access == "copy":
            if st not in READABLE or sha is None:
                access = "review"
                issues.append({"code": "copy_blocked", "reason": "status_or_hash", "status": st})
            else:
                cand, n = f"{tdir}/{kdir}/{stem}{ext}", 1
                while fkey(cand) in used:
                    n += 1
                    cand = f"{tdir}/{kdir}/{stem}_{n}{ext}"
                used.add(fkey(cand))
                dest = cand
        row = {"id": fid, "path": path, "sha256": sha, "size": f.get("size"), "status": st,
               "access": access, "requested_access": requested, "dest": dest,
               "archive": {"topic_dir": tdir, "kind_dir": kdir, "name_basis": basis},
               "metadata": md, "evidence": ev_out, "duplicate_of": None, "groups": [], "issues": issues}
        docs.append(row)
        docs_by_id[fid] = row

    gmap, attach_flag = {}, set()

    def add(t, key, label, fid):
        gmap.setdefault((t, key), {"label": label, "members": []})["members"].append(fid)

    for d in docs:
        fid, md = d["id"], d["metadata"]
        if d["access"] == "deny":
            continue
        if d["sha256"]:
            add("same_sha256", d["sha256"], d["sha256"], fid)
        if md["doi"]["value"]:
            add("same_doi", norm_doi(md["doi"]["value"]), md["doi"]["value"], fid)
        if md["title"]["value"]:
            add("same_title", norm(md["title"]["value"]), md["title"]["value"], fid)
        for t in md["tags"]:
            add("tag", norm(t["value"]), t["value"], fid)
        pp = PurePosixPath(d["path"])
        toks = [t for t in re.split(r"[_\-\s.]+", pp.stem) if t]
        stripped = False
        while len(toks) > 1 and toks[-1].casefold() in ATTACH_TOKENS:
            toks.pop(); stripped = True
        k = md["kind"]["value"]
        if stripped or (k and k.casefold() in ATTACH_KINDS):
            attach_flag.add(fid)
        add("attachment_candidate", fkey(str(pp.parent) + "/" + "_".join(toks)), str(pp.parent) + "/" + "_".join(toks), fid)

    def distinct(members, field, fn):
        return {fn(docs_by_id[m]["metadata"][field]["value"]) for m in members
                if docs_by_id[m]["metadata"][field]["value"]}

    groups, conflict_groups = [], {}
    for (t, key) in sorted(gmap):
        g = gmap[(t, key)]
        mem = g["members"]
        if len(mem) < 2 or (t == "attachment_candidate" and not any(m in attach_flag for m in mem)):
            continue
        flags = []
        if t == "same_sha256":
            for m in mem[1:]:
                docs_by_id[m]["duplicate_of"] = mem[0]
                docs_by_id[m]["issues"].append({"code": "duplicate_bytes", "of": mem[0]})
            if len(distinct(mem, "title", norm)) > 1 or len(distinct(mem, "doi", norm_doi)) > 1:
                flags.append("same_bytes_metadata_conflict")
        elif t == "same_doi":
            if len(distinct(mem, "title", norm)) > 1:
                flags.append("doi_title_conflict")
            if len(distinct(mem, "version", norm)) > 1:
                flags.append("version_variants")
        elif t == "same_title":
            if len(distinct(mem, "author", norm)) > 1:
                flags.append("title_author_conflict")
            if len(distinct(mem, "doi", norm_doi)) > 1:
                flags.append("title_doi_conflict")
            if len(distinct(mem, "version", norm)) > 1:
                flags.append("version_variants")
        gid = f"G{len(groups) + 1:04d}"
        groups.append({"id": gid, "type": t, "key": key, "label": g["label"], "members": mem, "flags": flags})
        conflicts = [x for x in flags if x.endswith("conflict")]
        if conflicts:
            conflict_groups[gid] = set(mem)
        for m in mem:
            docs_by_id[m]["groups"].append(gid)
            if conflicts:
                docs_by_id[m]["issues"].append({"code": "suspected_conflict", "group": gid, "flags": conflicts})

    searchable = [d for d in docs if d["access"] != "deny"]
    alias_index, entries = {}, {}
    for d in searchable:
        md, ent = d["metadata"], []
        for k in SCALAR:
            if md[k]["value"]:
                ent.append((k, md[k]["value"], md[k]["state"]))
        for k, lbl in (("aliases", "alias"), ("tags", "tag")):
            for it in md[k]:
                ent.append((lbl, it["value"], it["state"]))
        ent.append(("path", d["path"], "scan"))
        entries[d["id"]] = ent
        for field, val, state in ent:
            if field in ("title", "alias", "doi"):
                key = norm(norm_doi(val)) if field == "doi" else norm(val)
                alias_index.setdefault(key, {"entries": [], "ambiguous": False})["entries"].append(
                    {"id": d["id"], "field": field, "value": val, "state": state})
    for v in alias_index.values():
        v["ambiguous"] = len({e["id"] for e in v["entries"]}) > 1

    def match(qraw, val, field):
        if nfc(val) == qraw:
            return "exact"
        nq, nv = (norm(norm_doi(qraw)), norm(norm_doi(val))) if field == "doi" else (norm(qraw), norm(val))
        if nq == nv:
            return "normalized"
        if nq and nq in nv:
            return "contains"
        return None

    q_out = []
    for q in queries:
        raw = q.get("text")
        if not isinstance(raw, str) or not norm(raw):
            q_out.append({"id": q["id"], "text": raw, "status": "invalid", "hits": [], "documents": [], "conflict_groups": []})
            continue
        qraw, nq, hits = nfc(raw), norm(raw), []
        for d in searchable:
            for field, val, state in entries[d["id"]]:
                m = match(qraw, val, field)
                if m:
                    hits.append({"id": d["id"], "path": d["path"], "field": field, "value": val, "state": state,
                                 "match": m, "source": "scan.path" if field == "path" else "choices"})
            count = 0
            for ln, line in enumerate(lines_of(d["id"]), 1):
                if nq in norm(line):
                    count += 1
                    if count <= TEXT_HITS:
                        hits.append({"id": d["id"], "path": d["path"], "field": "text", "line": ln,
                                     "quote": line.strip()[:QUOTE_LIMIT], "state": "source_text",
                                     "match": "raw" if qraw in nfc(line) else "normalized", "source": "scan.text"})
            if count > TEXT_HITS:
                hits.append({"id": d["id"], "path": d["path"], "field": "text", "more_lines": count - TEXT_HITS,
                             "state": "source_text", "match": "normalized", "source": "scan.text"})
        hits.sort(key=lambda h: (MATCH_RANK[h["match"]], h["id"], h["field"], h.get("line", 0)))
        ids = sorted({h["id"] for h in hits})
        cg = sorted(g for g, mem in conflict_groups.items() if mem & set(ids))
        q_out.append({"id": q["id"], "text": raw, "status": "miss" if not ids else ("unique" if len(ids) == 1 else "ambiguous"),
                      "hits": hits, "documents": ids, "conflict_groups": cg})

    plan = {"plan_version": PLAN_VERSION, "documents": docs, "queries": q_out, "groups": groups,
            "alias_index": alias_index,
            "notes": {"verified": "字段值包含于唯一定位的原文引句",
                      "unverified": "工单声明，缺少有效原文证据，不得视为已核实",
                      "ticket_assigned": "工单分配的分类/别名/标签，不代表出版事实",
                      "deny": "deny 项不参与引证、分组、检索或别名索引"}}
    data = (json.dumps(plan, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
    try:
        with open(out_p, "xb") as fh:
            fh.write(data)
    except FileExistsError:
        try:
            same = out_p.is_file() and not out_p.is_symlink() and out_p.read_bytes() == data
        except OSError as e:
            die(f"无法读取已有 plan.json: {e}", 1)
        if same:
            emit(sys.stdout, "plan.json 已存在且字节一致")
            return 0
        die("plan.json 已存在且内容不同，未覆盖；请使用新的 WORK 目录", 1)
    except OSError as e:
        die(f"无法创建 plan.json: {e}", 1)
    emit(sys.stdout, f"plan.json 写入完成: {len(docs)} 个文档, {len(q_out)} 个查询")
    return 0


if __name__ == "__main__":
    sys.exit(main())
