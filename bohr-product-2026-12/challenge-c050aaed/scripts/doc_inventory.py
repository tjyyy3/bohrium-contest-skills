#!/usr/bin/env python3
"""Deterministic file inventory, format/encryption/XML probe, administrative
metadata/alias/color-legend ingestion (preserving conflicts), exact-duplicate
grouping, and Union-Find + topological `supersedes` version-lineage resolution.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

READING_EXTENSIONS = {
    ".pdf", ".md", ".markdown", ".txt", ".json", ".jsonl", ".html", ".htm",
    ".docx", ".csv", ".tsv", ".rst", ".tex", ".bib", ".ris",
}
ADMIN_KEYWORDS = (
    "manifest", "version_note", "version-note", "versioning", "aliases",
    "alias_map", "metadata", "catalog", "color_legend", "changelog",
)
VERSION_SUFFIX_RE = re.compile(
    r"(?:[_\-\s]+(?:v\d+(?:\.\d+)*|rev\d+|r\d+|draft|preprint|submitted|accepted|"
    r"revised|camera[_\-]?ready|final|annotated|copy|dup\d*)|\s*\(\d+\))+$",
    re.IGNORECASE,
)
STAGE_RANKS = {"draft": 10, "preprint": 20, "submitted": 30, "revised": 40, "accepted": 50, "camera_ready": 60, "camera-ready": 60, "final": 70}
KNOWN_COLORS = ("yellow", "pink", "red", "blue", "green", "orange", "purple", "gray", "grey", "cyan")


def compute_sha256(path: Path) -> tuple[str, str, str]:
    h = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest(), "ok", ""
    except PermissionError as exc:
        return "", "permission_denied", str(exc)
    except OSError as exc:
        return "", "read_error", str(exc)


def normalize_stem(filename: str) -> str:
    stem = Path(filename).stem
    prev, cur = None, stem
    while cur != prev:
        prev, cur = cur, VERSION_SUFFIX_RE.sub("", cur).strip(" _-")
    return re.sub(r"[\s_\-]+", "_", cur.lower()) or stem.lower()


def extract_version_rank(label_or_name: str) -> tuple[int, tuple[int, ...], str]:
    low = label_or_name.lower()
    if (m := re.search(r"(?:^|[_\-\s.])v(\d+(?:\.\d+)*)(?:$|[_\-\s.])", low)):
        return (50, tuple(int(p) for p in m.group(1).split(".")), f"v{m.group(1)}")
    if (m := re.search(r"(?:^|[_\-\s.])(?:rev|r)(\d+)(?:$|[_\-\s.])", low)):
        return (35, (int(m.group(1)),), f"rev{m.group(1)}")
    for stage, rank in STAGE_RANKS.items():
        if re.search(rf"(?:^|[_\-\s.]){re.escape(stage)}(?:$|[_\-\s.])", low):
            return (rank, (0,), stage)
    return (0, (0,), "unspecified")


def _read_head_tail(path: Path, head_n: int = 2048, tail_n: int = 8192) -> tuple[bytes, bytes]:
    try:
        with path.open("rb") as fh:
            head = fh.read(head_n)
            fh.seek(0, os.SEEK_END)
            sz = fh.tell()
            if sz > head_n:
                fh.seek(max(0, sz - tail_n))
                tail = fh.read(tail_n)
            else:
                tail = head
            return head, tail
    except OSError:
        return b"", b""


def _probe_format(path: Path, ext: str, size: int, hstat: str) -> str:
    if hstat != "ok":
        return hstat
    if size == 0:
        return "empty_file"
    if ext == ".pdf":
        hb, tb = _read_head_tail(path)
        hs, ts = hb.decode("latin-1", errors="ignore"), tb.decode("latin-1", errors="ignore")
        if not hs.lstrip().startswith("%PDF-"):
            return "corrupt_or_non_pdf"
        return "encrypted_pdf" if ("/Encrypt" in hs or "/Encrypt" in ts) else "ok"
    if ext == ".docx":
        try:
            with zipfile.ZipFile(path, "r") as zf:
                names = set(zf.namelist())
                if "word/document.xml" not in names:
                    return "corrupt_docx"
                ET.fromstring(zf.read("word/document.xml"))
                if "word/comments.xml" in names:
                    ET.fromstring(zf.read("word/comments.xml"))
            return "ok"
        except (zipfile.BadZipFile, ET.ParseError, OSError, KeyError):
            return "corrupt_docx"
    if ext == ".json":
        try:
            json.loads(path.read_text(encoding="utf-8"))
            return "ok"
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return "malformed_json"
    if ext == ".jsonl":
        try:
            any_ok = False
            for idx, ln in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if ln.strip():
                    json.loads(ln)
                    any_ok = True
                    if idx > 500:
                        break
            return "ok" if any_ok else "empty_file"
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return "malformed_jsonl"
    if ext in (".csv", ".tsv"):
        try:
            raw = path.read_text(encoding="utf-8-sig")
            if not raw.strip():
                return "empty_file"
            return "ok" if list(csv.reader(io.StringIO(raw), delimiter="\t" if ext == ".tsv" else ",")) else "empty_file"
        except (OSError, UnicodeDecodeError, csv.Error):
            return "malformed_csv"
    return "ok"


def _classify_role(rel_path: str, ext: str) -> str:
    if rel_path.lower() in ("case.json", "task.md"):
        return "case_descriptor"
    if any(k in Path(rel_path).name.lower() for k in ADMIN_KEYWORDS) and ext in (".json", ".jsonl", ".md", ".txt", ".csv", ".tsv", ".yaml", ".yml"):
        return "admin_metadata"
    return "reading_material" if ext in READING_EXTENSIONS else "other_or_unsupported"


def _header_meta(path: Path, ext: str) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if ext not in (".md", ".markdown", ".txt", ".html", ".htm"):
        return meta
    try:
        head = path.read_bytes()[:8192].decode("utf-8", errors="replace")
    except OSError:
        return meta
    if ext in (".html", ".htm"):
        if (mt := re.search(r"<title[^>]*>(.*?)</title>", head, re.IGNORECASE | re.DOTALL)):
            meta["title"] = re.sub(r"\s+", " ", mt.group(1)).strip()
        for mm in re.finditer(r'<meta\s+[^>]*name=["\']([^"\']+)["\'][^>]*content=["\']([^"\']+)["\']', head, re.IGNORECASE):
            k, v = mm.group(1).strip().lower(), mm.group(2).strip()
            if k in ("citation_title", "dc.title", "title") and "title" not in meta:
                meta["title"] = v
            elif k in ("citation_doi", "dc.identifier", "doi"):
                meta["doi"] = v
            elif k in ("citation_author", "author", "dc.creator"):
                meta.setdefault("authors", []).append(v)
            elif k in ("citation_date", "date", "dc.date"):
                meta["date"] = v
        return meta
    for line in head.splitlines()[:45]:
        s = line.strip()
        if s.startswith("# ") and "title" not in meta:
            meta["title"] = s[2:].strip()
        for key, pat in (
            ("doi", r"(?:doi\s*[:=]\s*|https?://doi\.org/)(10\.\d{4,9}/[^\s\],;>]+)"),
            ("arxiv_id", r"(?:arxiv\s*[:=]\s*|arxiv\.org/abs/)(\d{4}\.\d{4,5}(?:v\d+)?)"),
            ("version_label", r"^(?:version|版本)\s*[:：]\s*(.+)$"),
            ("authors", r"^(?:authors?|作者)\s*[:：]\s*(.+)$"),
            ("date", r"^(?:date|year|日期|年份)\s*[:：]\s*(.+)$"),
        ):
            if key not in meta and (m := re.search(pat, s, re.IGNORECASE)):
                val = m.group(1).strip()
                meta[key] = [a.strip() for a in re.split(r"[;,，、]", val) if a.strip()] if key == "authors" else val
    return meta


def _nested_dicts(obj: Any, depth: int = 0) -> list[dict[str, Any]]:
    if depth > 4 or not isinstance(obj, dict):
        return []
    out = [obj]
    for k, v in obj.items():
        if k not in ("output_contract", "schema", "questions", "queries", "searches", "annotations", "highlights") and isinstance(v, dict):
            out.extend(_nested_dicts(v, depth + 1))
    return out


def _record_kv_conflict(
    store: dict[str, str], store_all: dict[str, list[str]], srcs: dict[str, str],
    conflicts: list[dict[str, Any]], ctype: str, cid_prefix: str, key: str, val: str, src: str,
) -> None:
    k, v = key.strip(), val.strip()
    if not k or not v:
        return
    if v not in store_all.setdefault(k, []):
        store_all[k].append(v)
    if k in store and store[k] != v:
        ps = srcs.get(k, "")
        conflicts.append({
            "conflict_id": f"{cid_prefix}-{len(conflicts)+1:03d}", "conflict_type": ctype, "target": k,
            "details": f"'{k}' has conflicting declarations: '{store[k]}' ({ps}) vs '{v}' ({src})",
            "sources": [s for s in (ps, src) if s],
        })
    elif k not in store:
        store[k], srcs[k] = v, src


def _parse_admin_files(input_dir: Path, inventory: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    info: dict[str, Any] = {"declared_documents": [], "aliases": {}, "aliases_all": {}, "color_legend": {}, "color_legend_all": {}, "version_notes": [], "admin_files_read": []}
    conflicts, c_srcs, a_srcs = [], {}, {}
    sup_re = re.compile(r"([^\s,;]+)\s+(?:supersedes|replaces|updates|替代|更新)\s+([^\s,;]+)", re.IGNORECASE)

    for it in inventory:
        if it["file_role"] not in ("admin_metadata", "case_descriptor") or it["format_status"] != "ok":
            continue
        fp = input_dir / it["rel_path"]
        info["admin_files_read"].append(it["rel_path"])

        if it["ext"] == ".json":
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            if any(isinstance(data.get(k), list) and any(isinstance(x, dict) for x in data[k]) for k in ("annotations", "highlights", "notes", "reading_notes", "clips")):
                it["has_embedded_annotations"] = True
            for blk in _nested_dicts(data):
                cl = blk.get("color_legend") or blk.get("color_map") or blk.get("color_conventions")
                if isinstance(cl, dict):
                    for col, mng in cl.items():
                        _record_kv_conflict(info["color_legend"], info["color_legend_all"], c_srcs, conflicts, "color_convention_conflict", "CONF-LEGEND", str(col).lower(), str(mng), it["rel_path"])
                al = blk.get("aliases") or blk.get("alias_map")
                if isinstance(al, dict):
                    for a, t in al.items():
                        _record_kv_conflict(info["aliases"], info["aliases_all"], a_srcs, conflicts, "duplicate_alias_conflict", "CONF-ALIAS", str(a), str(t), it["rel_path"])
                elif isinstance(al, list):
                    for row in al:
                        if isinstance(row, dict) and row.get("alias") and (row.get("target") or row.get("path")):
                            _record_kv_conflict(info["aliases"], info["aliases_all"], a_srcs, conflicts, "duplicate_alias_conflict", "CONF-ALIAS", str(row["alias"]), str(row.get("target") or row.get("path")), it["rel_path"])
                for vk in ("version_notes", "version_relations", "supersedes"):
                    if isinstance(blk.get(vk), list):
                        for vn in blk[vk]:
                            if isinstance(vn, dict) and (vn.get("newer") or vn.get("supersedes")):
                                nw, ol = str(vn.get("newer") or vn.get("file") or vn.get("rel_path") or "").strip(), str(vn.get("older") or vn.get("supersedes") or "").strip()
                                if nw and ol:
                                    info["version_notes"].append({"source": it["rel_path"], "line": 0, "newer": nw, "older": ol, "raw_note": str(vn.get("note") or f"{nw} supersedes {ol}")})
                            elif isinstance(vn, str) and (ms := sup_re.search(vn)):
                                info["version_notes"].append({"source": it["rel_path"], "line": 0, "newer": ms.group(1).strip("`'\""), "older": ms.group(2).strip("`'\""), "raw_note": vn.strip()})
                for dk in ("documents", "files", "library", "materials", "catalog"):
                    if isinstance(blk.get(dk), list):
                        for e in blk[dk]:
                            if isinstance(e, dict) and any(k in e for k in ("rel_path", "path", "file", "filename", "title", "doi")):
                                ec = dict(e)
                                ec["_declared_in"] = it["rel_path"]
                                info["declared_documents"].append(ec)

        elif it["ext"] in (".csv", ".tsv") and it["file_role"] == "admin_metadata":
            try:
                rdr = csv.DictReader(io.StringIO(fp.read_text(encoding="utf-8-sig", errors="replace")), delimiter="\t" if it["ext"] == ".tsv" else ",")
                if {f.strip().lower() for f in (rdr.fieldnames or []) if f} & {"quote", "verbatim_quote", "highlight", "note", "comment", "批注", "原文"}:
                    it["has_embedded_annotations"] = True
                for row in rdr:
                    rl = {str(k).strip().lower(): str(v or "").strip() for k, v in row.items() if k}
                    if rl.get("alias") and (rl.get("target") or rl.get("rel_path") or rl.get("path")):
                        _record_kv_conflict(info["aliases"], info["aliases_all"], a_srcs, conflicts, "duplicate_alias_conflict", "CONF-ALIAS", rl["alias"], rl.get("target") or rl.get("rel_path") or rl.get("path"), it["rel_path"])
                    if rl.get("color") and (rl.get("meaning") or rl.get("tag") or rl.get("semantics")):
                        _record_kv_conflict(info["color_legend"], info["color_legend_all"], c_srcs, conflicts, "color_convention_conflict", "CONF-LEGEND", rl["color"].lower(), rl.get("meaning") or rl.get("tag") or rl.get("semantics"), it["rel_path"])
                    if rl.get("newer") and rl.get("older"):
                        info["version_notes"].append({"source": it["rel_path"], "line": 0, "newer": rl["newer"], "older": rl["older"], "raw_note": f"{rl['newer']} supersedes {rl['older']}"})
                    if rl.get("rel_path") or rl.get("path") or rl.get("file"):
                        ec = dict(rl)
                        ec["_declared_in"] = it["rel_path"]
                        info["declared_documents"].append(ec)
            except csv.Error:
                continue

        elif it["ext"] in (".md", ".markdown", ".txt", ".yaml", ".yml") and it["file_role"] == "admin_metadata":
            for lno, line in enumerate(fp.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                s = line.strip()
                if not s:
                    continue
                if (mc := re.match(r"^[-*]?\s*(?:color\s+)?([a-zA-Z#0-9]+)\s*[:：=]\s*(.+)$", s, re.IGNORECASE)) and mc.group(1).lower() in KNOWN_COLORS:
                    _record_kv_conflict(info["color_legend"], info["color_legend_all"], c_srcs, conflicts, "color_convention_conflict", "CONF-LEGEND", mc.group(1).lower(), mc.group(2), it["rel_path"])
                if (ms := sup_re.search(s)):
                    info["version_notes"].append({"source": it["rel_path"], "line": lno, "newer": ms.group(1).strip("`'\""), "older": ms.group(2).strip("`'\""), "raw_note": s})
                if (ma := re.search(r"alias\s+([^\s:=]+)\s*(?:->|=|:|指向)\s*([^\s,;]+)", s, re.IGNORECASE)):
                    _record_kv_conflict(info["aliases"], info["aliases_all"], a_srcs, conflicts, "duplicate_alias_conflict", "CONF-ALIAS", ma.group(1).strip("`'\""), ma.group(2).strip("`'\""), it["rel_path"])
    return info, conflicts


def _resolve_ref(ref: str, by_rel: dict[str, Any], by_name: dict[str, list[Any]], by_id: dict[str, Any], aliases: dict[str, str]) -> dict[str, Any] | None:
    if not ref:
        return None
    cl = aliases.get(ref.strip(), ref.strip()).replace("\\", "/")
    if cl in by_rel:
        return by_rel[cl]
    if cl in by_id:
        return by_id[cl]
    cands = by_name.get(Path(cl).name, [])
    return cands[0] if len(cands) == 1 else None


def _topo_order(items: list[dict[str, Any]], edges: dict[str, set[str]], dup_map: dict[str, str], conflicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = {x["doc_id"] for x in items}
    by_id = {x["doc_id"]: x for x in items}
    bkey = lambda did: (by_id[did]["version_rank_hint"][0], tuple(by_id[did]["version_rank_hint"][1]), 0 if did not in dup_map else -1, by_id[did]["rel_path"])
    indeg, adj = {d: 0 for d in ids}, {d: set() for d in ids}
    for o, ns in edges.items():
        if o in ids:
            for nw in ns:
                if nw in ids and nw != o and nw not in adj[o]:
                    adj[o].add(nw)
                    indeg[nw] += 1
    out, ready = [], sorted([d for d, deg in indeg.items() if deg == 0], key=bkey)
    while ready:
        cur = ready.pop(0)
        out.append(cur)
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
                ready.sort(key=bkey)
    if len(out) < len(ids):
        rem = sorted(ids - set(out), key=bkey)
        conflicts.append({"conflict_id": f"CONF-VERCYCLE-{len(conflicts)+1:03d}", "conflict_type": "version_cycle_conflict", "target": ", ".join(by_id[d]["rel_path"] for d in rem), "details": f"Cyclic supersedes directives detected among {[by_id[d]['rel_path'] for d in rem]}.", "sources": [by_id[d]["rel_path"] for d in rem]})
        out.extend(rem)
    return [by_id[d] for d in out]


def scan_inventory(input_dir: Path) -> dict[str, Any]:
    if not input_dir.exists() or not input_dir.is_dir():
        return {"inventory": [], "exact_duplicates": [], "version_relations": [], "metadata": {"declared_documents": [], "aliases": {}, "aliases_all": {}, "color_legend": {}, "color_legend_all": {}, "version_notes": [], "admin_files_read": []}, "conflicts": [], "errors": [{"stage": "inventory", "error": f"Input directory does not exist: {input_dir}"}]}

    raw_paths, errors = [], []
    for dp_s, dns, fns in os.walk(input_dir, followlinks=False):
        dns.sort()
        fns.sort()
        dp = Path(dp_s)
        for dn in list(dns):
            if (p := dp / dn).is_symlink():
                raw_paths.append((p.relative_to(input_dir).as_posix(), p, True))
                dns.remove(dn)
        for fn in fns:
            p = dp / fn
            raw_paths.append((p.relative_to(input_dir).as_posix(), p, p.is_symlink()))
    raw_paths.sort(key=lambda t: t[0])

    inv = []
    for idx, (rel, fp, is_lnk) in enumerate(raw_paths, 1):
        did, ext, role = f"DOC-{idx:03d}", fp.suffix.lower(), _classify_role(rel, fp.suffix.lower())
        if is_lnk:
            inv.append({"doc_id": did, "rel_path": rel, "filename": fp.name, "ext": ext, "file_role": role, "size_bytes": 0, "mtime_utc": "", "sha256": "", "hash_status": "skipped_symlink", "format_status": "skipped_symlink", "readable": False, "header_metadata": {}, "normalized_stem": normalize_stem(fp.name), "version_rank_hint": list(extract_version_rank(fp.name)), "has_embedded_annotations": False})
            errors.append({"stage": "inventory", "rel_path": rel, "error": "symlink_skipped_for_safety"})
            continue
        try:
            st = fp.stat()
            sz, mt = st.st_size, datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except OSError as exc:
            sz, mt = 0, ""
            errors.append({"stage": "inventory", "rel_path": rel, "error": f"stat_failed: {exc}"})
        sha, hst, herr = compute_sha256(fp)
        fst = _probe_format(fp, ext, sz, hst)
        if herr:
            errors.append({"stage": "inventory", "rel_path": rel, "error": herr})
        elif fst != "ok":
            errors.append({"stage": "inventory", "rel_path": rel, "error": fst})
        hmeta = _header_meta(fp, ext) if hst == "ok" else {}
        rk = extract_version_rank(hmeta.get("version_label", "") or fp.name)
        inv.append({"doc_id": did, "rel_path": rel, "filename": fp.name, "ext": ext, "file_role": role, "size_bytes": sz, "mtime_utc": mt, "sha256": sha, "hash_status": hst, "format_status": fst, "readable": fst == "ok" and role != "other_or_unsupported", "header_metadata": hmeta, "normalized_stem": normalize_stem(fp.name), "version_rank_hint": [rk[0], list(rk[1]), rk[2]], "has_embedded_annotations": False})

    admin, conflicts = _parse_admin_files(input_dir, inv)
    by_rel, by_id, by_name = {i["rel_path"]: i for i in inv}, {i["doc_id"]: i for i in inv}, {}
    for i in inv:
        by_name.setdefault(i["filename"], []).append(i)

    for decl in admin["declared_documents"]:
        tref = str(decl.get("rel_path") or decl.get("path") or decl.get("file") or decl.get("filename") or "")
        m = _resolve_ref(tref, by_rel, by_name, by_id, admin["aliases"])
        if not m:
            continue
        m["declared_metadata"] = decl
        hdr = m["header_metadata"]
        for fld in ("title", "doi", "arxiv_id"):
            if fld in decl and fld in hdr and str(decl[fld]).strip().lower() != str(hdr[fld]).strip().lower():
                conflicts.append({"conflict_id": f"CONF-META-{len(conflicts)+1:03d}", "conflict_type": "metadata_conflict", "target": m["rel_path"], "details": f"Field '{fld}' differs between manifest ({decl[fld]}) and file header ({hdr[fld]})", "sources": [decl.get("_declared_in", ""), m["rel_path"]]})
        if "version_label" in decl:
            rk = extract_version_rank(str(decl["version_label"]))
            m["version_rank_hint"] = [rk[0], list(rk[1]), str(decl["version_label"])]

    sha_grps: dict[str, list[dict[str, Any]]] = {}
    for i in inv:
        if i["file_role"] == "reading_material" and i["sha256"]:
            sha_grps.setdefault(i["sha256"], []).append(i)
    dups, dup_map = [], {}
    for sha, grp in sorted(sha_grps.items()):
        if len(grp) < 2:
            continue
        sgrp = sorted(grp, key=lambda x: (1 if re.search(r"(copy|dup|\(\d+\))", x["filename"], re.IGNORECASE) else 0, x["rel_path"].count("/"), x["rel_path"]))
        canon, ds = sgrp[0], sgrp[1:]
        for d in ds:
            dup_map[d["doc_id"]] = canon["doc_id"]
        dups.append({"sha256": sha, "canonical_doc_id": canon["doc_id"], "canonical_rel_path": canon["rel_path"], "duplicate_doc_ids": [d["doc_id"] for d in ds], "duplicate_rel_paths": [d["rel_path"] for d in ds]})

    ritems = [i for i in inv if i["file_role"] == "reading_material"]
    par = {i["doc_id"]: i["doc_id"] for i in ritems}
    gbasis, glabel = {}, {}
    def _find(x: str) -> str:
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    def _union(a: str, b: str, basis: str, lbl: str) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            rt, ch = (ra, rb) if ra < rb else (rb, ra)
            par[ch], gbasis[rt], glabel[rt] = rt, basis, lbl

    kfirst: dict[str, tuple[str, str]] = {}
    for it in ritems:
        dl, hd = it.get("declared_metadata", {}), it.get("header_metadata", {})
        if dl.get("canonical_group"):
            gk, bs = f"group:{dl['canonical_group']}", "declared_canonical_group"
        elif dl.get("doi") or hd.get("doi"):
            gk, bs = f"doi:{str(dl.get('doi') or hd.get('doi')).lower().strip()}", "doi_match"
        elif dl.get("arxiv_id") or hd.get("arxiv_id"):
            gk, bs = f"arxiv:{re.sub(r'v\\d+$', '', str(dl.get('arxiv_id') or hd.get('arxiv_id')).lower().strip())}", "arxiv_id_match"
        else:
            gk, bs = f"stem:{it['normalized_stem']}", "normalized_filename_stem"
        if gk in kfirst:
            _union(kfirst[gk][0], it["doc_id"], kfirst[gk][1], gk)
        else:
            kfirst[gk] = (it["doc_id"], bs)
            gbasis[it["doc_id"]], glabel[it["doc_id"]] = bs, gk

    edges: dict[str, set[str]] = {}
    for vn in admin["version_notes"]:
        nw, ol = _resolve_ref(vn["newer"], by_rel, by_name, by_id, admin["aliases"]), _resolve_ref(vn["older"], by_rel, by_name, by_id, admin["aliases"])
        if nw and ol and nw["doc_id"] in par and ol["doc_id"] in par:
            _union(ol["doc_id"], nw["doc_id"], "explicit_supersedes_note", f"supersedes:{ol['filename']}->{nw['filename']}")
            edges.setdefault(ol["doc_id"], set()).add(nw["doc_id"])

    comps: dict[str, list[dict[str, Any]]] = {}
    for it in ritems:
        comps.setdefault(_find(it["doc_id"]), []).append(it)
    vrels = []
    for gi, (rt, its) in enumerate(sorted(comps.items()), 1):
        ordered = _topo_order(its, edges, dup_map, conflicts)
        nd = [x for x in ordered if x["doc_id"] not in dup_map]
        canon = nd[-1] if nd else ordered[-1]
        for x in ordered:
            x["canonical_doc_id"], x["version_label"], x["is_exact_duplicate"] = canon["doc_id"], str(x["version_rank_hint"][2]), x["doc_id"] in dup_map
        if len(ordered) > 1:
            vrels.append({
                "group_id": f"VERGRP-{gi:03d}", "group_key": glabel.get(rt, f"group:{rt}"),
                "relation_basis": gbasis.get(rt, "normalized_filename_stem"),
                "canonical_doc_id": canon["doc_id"], "canonical_rel_path": canon["rel_path"],
                "versions": [{"doc_id": x["doc_id"], "rel_path": x["rel_path"], "version_label": x["version_label"], "sha256": x["sha256"], "is_exact_duplicate": x["is_exact_duplicate"], "role": "canonical_latest" if x["doc_id"] == canon["doc_id"] else ("exact_duplicate" if x["is_exact_duplicate"] else "older_or_alternate_version")} for x in ordered],
            })
    return {"inventory": inv, "exact_duplicates": dups, "version_relations": vrels, "metadata": admin, "conflicts": conflicts, "errors": errors}
