#!/usr/bin/env python3
"""Deterministic file inventory, permission check, metadata/alias discovery,
exact-duplicate detection, and version-relation resolution.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import zipfile


READING_EXTENSIONS = {
    ".pdf",
    ".md",
    ".markdown",
    ".txt",
    ".json",
    ".jsonl",
    ".html",
    ".htm",
    ".docx",
    ".rst",
    ".tex",
    ".bib",
    ".ris",
}

ADMIN_KEYWORDS = (
    "manifest",
    "version_note",
    "version-note",
    "versioning",
    "aliases",
    "alias_map",
    "metadata",
    "catalog",
    "color_legend",
    "changelog",
)

VERSION_SUFFIX_RE = re.compile(
    r"(?:[_\-\s]+(?:v\d+(?:\.\d+)*|rev\d+|r\d+|draft|preprint|submitted|accepted|"
    r"revised|camera[_\-]?ready|final|annotated|copy|dup\d*)|\s*\(\d+\))+$",
    re.IGNORECASE,
)

VERSION_TOKEN_RE = re.compile(
    r"(?:^|[_\-\s])(v(\d+(?:\.\d+)*)|rev(\d+)|r(\d+)|draft|preprint|submitted|"
    r"accepted|revised|camera[_\-]?ready|final)(?:$|[_\-\s.])",
    re.IGNORECASE,
)

STAGE_RANKS = {
    "draft": 10,
    "preprint": 20,
    "submitted": 30,
    "revised": 40,
    "accepted": 50,
    "camera_ready": 60,
    "camera-ready": 60,
    "final": 70,
}


def compute_sha256(path: Path) -> tuple[str, str, str]:
    """Return (sha256_hex, status, error_msg) without crashing on unreadable files."""
    h = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest(), "ok", ""
    except PermissionError as exc:
        return "", "permission_denied", str(exc)
    except OSError as exc:
        return "", "read_error", str(exc)


def normalize_stem(filename: str) -> str:
    """Strip extension and trailing version/copy markers for candidate grouping."""
    stem = Path(filename).stem
    prev = None
    cur = stem
    while cur != prev:
        prev = cur
        cur = VERSION_SUFFIX_RE.sub("", cur).strip(" _-")
    return re.sub(r"[\s_\-]+", "_", cur.lower()) or stem.lower()


def extract_version_rank(label_or_name: str) -> tuple[int, tuple[int, ...], str]:
    """Return deterministic sort key (stage_rank, semver_tuple, raw_label) for ordering versions."""
    low = label_or_name.lower()
    m_sem = re.search(r"(?:^|[_\-\s.])v(\d+(?:\.\d+)*)(?:$|[_\-\s.])", low)
    if m_sem:
        nums = tuple(int(p) for p in m_sem.group(1).split("."))
        return (50, nums, f"v{m_sem.group(1)}")
    m_rev = re.search(r"(?:^|[_\-\s.])(?:rev|r)(\d+)(?:$|[_\-\s.])", low)
    if m_rev:
        return (35, (int(m_rev.group(1)),), f"rev{m_rev.group(1)}")
    for stage, rank in STAGE_RANKS.items():
        if re.search(rf"(?:^|[_\-\s.]){re.escape(stage)}(?:$|[_\-\s.])", low):
            return (rank, (0,), stage)
    return (0, (0,), "unspecified")


def _safe_read_text_head(path: Path, max_bytes: int = 32768) -> str:
    try:
        raw = path.read_bytes()[:max_bytes]
        return raw.decode("utf-8", errors="replace")
    except OSError:
        return ""


def _probe_format_status(path: Path, ext: str, size_bytes: int, hash_status: str) -> str:
    if hash_status != "ok":
        return hash_status
    if size_bytes == 0:
        return "empty_file"
    if ext == ".pdf":
        head = _safe_read_text_head(path, 2048)
        if not head.lstrip().startswith("%PDF-"):
            return "corrupt_or_non_pdf"
        if "/Encrypt" in head:
            return "encrypted_pdf"
        return "ok"
    if ext == ".docx":
        try:
            with zipfile.ZipFile(path, "r") as zf:
                if "word/document.xml" not in zf.namelist():
                    return "corrupt_docx"
            return "ok"
        except (zipfile.BadZipFile, OSError):
            return "corrupt_docx"
    if ext == ".json":
        try:
            json.loads(path.read_text(encoding="utf-8"))
            return "ok"
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return "malformed_json"
    if ext == ".jsonl":
        try:
            for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.strip():
                    json.loads(line)
                    if idx > 200:
                        break
            return "ok"
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return "malformed_jsonl"
    return "ok"


def _classify_role(rel_path: str, ext: str) -> str:
    rel_low = rel_path.lower()
    name_low = Path(rel_path).name.lower()
    if rel_low in ("case.json", "task.md"):
        return "case_descriptor"
    if any(k in name_low for k in ADMIN_KEYWORDS) and ext in (
        ".json",
        ".jsonl",
        ".md",
        ".txt",
        ".csv",
        ".tsv",
        ".yaml",
        ".yml",
    ):
        return "admin_metadata"
    if ext in READING_EXTENSIONS:
        return "reading_material"
    return "other_or_unsupported"


def _extract_inline_header_meta(path: Path, ext: str) -> dict[str, Any]:
    """Read lightweight bibliographic metadata from text/MD/HTML headers without inventing fields."""
    meta: dict[str, Any] = {}
    if ext not in (".md", ".markdown", ".txt", ".html", ".htm"):
        return meta
    head = _safe_read_text_head(path, 8192)
    if not head:
        return meta

    if ext in (".html", ".htm"):
        m_title = re.search(r"<title[^>]*>(.*?)</title>", head, re.IGNORECASE | re.DOTALL)
        if m_title:
            meta["title"] = re.sub(r"\s+", " ", m_title.group(1)).strip()
        for m_meta in re.finditer(
            r'<meta\s+[^>]*name=["\']([^"\']+)["\'][^>]*content=["\']([^"\']+)["\']',
            head,
            re.IGNORECASE,
        ):
            k = m_meta.group(1).strip().lower()
            v = m_meta.group(2).strip()
            if k in ("citation_title", "dc.title", "title") and "title" not in meta:
                meta["title"] = v
            elif k in ("citation_doi", "dc.identifier", "doi"):
                meta["doi"] = v
            elif k in ("citation_author", "author", "dc.creator"):
                meta.setdefault("authors", []).append(v)
            elif k in ("citation_date", "date", "dc.date"):
                meta["date"] = v
        return meta

    for line in head.splitlines()[:40]:
        s = line.strip()
        if s.startswith("# ") and "title" not in meta:
            meta["title"] = s[2:].strip()
        for key, pattern in (
            ("doi", r"(?:doi\s*[:=]\s*|https?://doi\.org/)(10\.\d{4,9}/[^\s\],;>]+)"),
            ("arxiv_id", r"(?:arxiv\s*[:=]\s*|arxiv\.org/abs/)(\d{4}\.\d{4,5}(?:v\d+)?)"),
            ("version_label", r"^(?:version|版本)\s*[:：]\s*(.+)$"),
            ("authors", r"^(?:authors?|作者)\s*[:：]\s*(.+)$"),
            ("date", r"^(?:date|year|日期|年份)\s*[:：]\s*(.+)$"),
        ):
            m = re.search(pattern, s, re.IGNORECASE)
            if m and key not in meta:
                val = m.group(1).strip()
                if key == "authors":
                    meta[key] = [a.strip() for a in re.split(r"[;,，、]", val) if a.strip()]
                else:
                    meta[key] = val
    return meta


def _parse_admin_files(
    input_dir: Path, inventory: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Extract declared aliases, version notes, document metadata, and color legend."""
    admin_info: dict[str, Any] = {
        "declared_documents": [],
        "aliases": {},
        "color_legend": {},
        "version_notes": [],
        "admin_files_read": [],
    }
    conflicts: list[dict[str, Any]] = []

    for item in inventory:
        if item["file_role"] not in ("admin_metadata", "case_descriptor"):
            continue
        if item["format_status"] != "ok":
            continue
        fpath = input_dir / item["rel_path"]
        admin_info["admin_files_read"].append(item["rel_path"])

        if item["ext"] == ".json":
            try:
                data = json.loads(fpath.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue

            if isinstance(data.get("color_legend"), dict):
                for col, meaning in data["color_legend"].items():
                    c_norm = str(col).strip().lower()
                    if c_norm in admin_info["color_legend"] and admin_info["color_legend"][c_norm] != str(meaning):
                        conflicts.append(
                            {
                                "conflict_id": f"CONF-LEGEND-{len(conflicts)+1:03d}",
                                "conflict_type": "color_convention_conflict",
                                "target": c_norm,
                                "details": (
                                    f"Color '{c_norm}' has conflicting declared meanings: "
                                    f"'{admin_info['color_legend'][c_norm]}' vs '{meaning}' in {item['rel_path']}"
                                ),
                                "sources": [item["rel_path"]],
                            }
                        )
                    else:
                        admin_info["color_legend"][c_norm] = str(meaning)

            if isinstance(data.get("aliases"), dict):
                for alias, target in data["aliases"].items():
                    a_key = str(alias).strip()
                    if a_key in admin_info["aliases"] and admin_info["aliases"][a_key] != str(target):
                        conflicts.append(
                            {
                                "conflict_id": f"CONF-ALIAS-{len(conflicts)+1:03d}",
                                "conflict_type": "duplicate_alias_conflict",
                                "target": a_key,
                                "details": (
                                    f"Alias '{a_key}' maps to '{admin_info['aliases'][a_key]}' "
                                    f"and '{target}' in {item['rel_path']}"
                                ),
                                "sources": [item["rel_path"]],
                            }
                        )
                    admin_info["aliases"][a_key] = str(target)

            docs_list = data.get("documents") or data.get("files") or data.get("library") or []
            if isinstance(docs_list, list):
                for entry in docs_list:
                    if isinstance(entry, dict):
                        entry_copy = dict(entry)
                        entry_copy["_declared_in"] = item["rel_path"]
                        admin_info["declared_documents"].append(entry_copy)

        elif item["ext"] in (".md", ".markdown", ".txt") and item["file_role"] == "admin_metadata":
            text = fpath.read_text(encoding="utf-8", errors="replace")
            for line_no, line in enumerate(text.splitlines(), 1):
                s = line.strip()
                if not s:
                    continue
                m_color = re.match(
                    r"^[-*]?\s*(?:color\s+)?([a-zA-Z#0-9]+)\s*[:：=]\s*(.+)$",
                    s,
                    re.IGNORECASE,
                )
                if m_color and m_color.group(1).lower() in (
                    "yellow",
                    "pink",
                    "red",
                    "blue",
                    "green",
                    "orange",
                    "purple",
                    "gray",
                ):
                    c_norm = m_color.group(1).lower()
                    admin_info["color_legend"].setdefault(c_norm, m_color.group(2).strip())

                m_sup = re.search(
                    r"([^\s,;]+)\s+(?:supersedes|replaces|updates|替代|更新)\s+([^\s,;]+)",
                    s,
                    re.IGNORECASE,
                )
                if m_sup:
                    admin_info["version_notes"].append(
                        {
                            "source": item["rel_path"],
                            "line": line_no,
                            "newer": m_sup.group(1).strip("`'\""),
                            "older": m_sup.group(2).strip("`'\""),
                            "raw_note": s,
                        }
                    )
                m_alias = re.search(
                    r"alias\s+([^\s:=]+)\s*(?:->|=|:|指向)\s*([^\s,;]+)",
                    s,
                    re.IGNORECASE,
                )
                if m_alias:
                    admin_info["aliases"][m_alias.group(1).strip("`'\"")] = m_alias.group(2).strip("`'\"")

    return admin_info, conflicts


def scan_inventory(input_dir: Path) -> dict[str, Any]:
    """Scan input_dir and return inventory, duplicates, version_relations, metadata, and conflicts."""
    if not input_dir.exists() or not input_dir.is_dir():
        return {
            "inventory": [],
            "exact_duplicates": [],
            "version_relations": [],
            "metadata": {"declared_documents": [], "aliases": {}, "color_legend": {}, "version_notes": []},
            "conflicts": [],
            "errors": [{"stage": "inventory", "error": f"Input directory does not exist: {input_dir}"}],
        }

    raw_paths: list[tuple[str, Path, bool]] = []
    errors: list[dict[str, Any]] = []

    for dirpath, dirnames, filenames in os.walk(input_dir, followlinks=False):
        dirnames.sort()
        filenames.sort()
        dp = Path(dirpath)
        for dname in list(dirnames):
            dpath = dp / dname
            if dpath.is_symlink():
                rel = dpath.relative_to(input_dir).as_posix()
                raw_paths.append((rel, dpath, True))
                dirnames.remove(dname)
        for fname in filenames:
            fpath = dp / fname
            rel = fpath.relative_to(input_dir).as_posix()
            raw_paths.append((rel, fpath, fpath.is_symlink()))

    raw_paths.sort(key=lambda t: t[0])

    inventory: list[dict[str, Any]] = []
    for idx, (rel, fpath, is_link) in enumerate(raw_paths, 1):
        doc_id = f"DOC-{idx:03d}"
        ext = fpath.suffix.lower()
        role = _classify_role(rel, ext)

        if is_link:
            inventory.append(
                {
                    "doc_id": doc_id,
                    "rel_path": rel,
                    "filename": fpath.name,
                    "ext": ext,
                    "file_role": role,
                    "size_bytes": 0,
                    "mtime_utc": "",
                    "sha256": "",
                    "hash_status": "skipped_symlink",
                    "format_status": "skipped_symlink",
                    "readable": False,
                    "header_metadata": {},
                    "normalized_stem": normalize_stem(fpath.name),
                    "version_rank_hint": list(extract_version_rank(fpath.name)),
                }
            )
            errors.append({"stage": "inventory", "rel_path": rel, "error": "symlink_skipped_for_safety"})
            continue

        try:
            st = fpath.stat()
            size_bytes = st.st_size
            mtime_utc = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except OSError as exc:
            size_bytes = 0
            mtime_utc = ""
            errors.append({"stage": "inventory", "rel_path": rel, "error": f"stat_failed: {exc}"})

        sha256, hash_status, hash_err = compute_sha256(fpath)
        fmt_status = _probe_format_status(fpath, ext, size_bytes, hash_status)
        readable = fmt_status == "ok" and role != "other_or_unsupported"
        if hash_err:
            errors.append({"stage": "inventory", "rel_path": rel, "error": hash_err})
        elif fmt_status != "ok":
            errors.append({"stage": "inventory", "rel_path": rel, "error": fmt_status})

        header_meta = _extract_inline_header_meta(fpath, ext) if hash_status == "ok" else {}
        rank_info = extract_version_rank(header_meta.get("version_label", "") or fpath.name)

        inventory.append(
            {
                "doc_id": doc_id,
                "rel_path": rel,
                "filename": fpath.name,
                "ext": ext,
                "file_role": role,
                "size_bytes": size_bytes,
                "mtime_utc": mtime_utc,
                "sha256": sha256,
                "hash_status": hash_status,
                "format_status": fmt_status,
                "readable": readable,
                "header_metadata": header_meta,
                "normalized_stem": normalize_stem(fpath.name),
                "version_rank_hint": [rank_info[0], list(rank_info[1]), rank_info[2]],
            }
        )

    admin_info, conflicts = _parse_admin_files(input_dir, inventory)

    # Bind declared metadata onto inventory items & detect metadata conflicts
    by_rel = {item["rel_path"]: item for item in inventory}
    by_name: dict[str, list[dict[str, Any]]] = {}
    for item in inventory:
        by_name.setdefault(item["filename"], []).append(item)

    for decl in admin_info["declared_documents"]:
        target_rel = decl.get("rel_path") or decl.get("path") or decl.get("file") or ""
        matched_item = by_rel.get(target_rel)
        if matched_item is None and target_rel:
            cands = by_name.get(Path(target_rel).name, [])
            if len(cands) == 1:
                matched_item = cands[0]
        if matched_item is None:
            continue

        matched_item["declared_metadata"] = decl
        hdr = matched_item["header_metadata"]
        for field in ("title", "doi", "arxiv_id"):
            if field in decl and field in hdr and str(decl[field]).strip().lower() != str(hdr[field]).strip().lower():
                conflicts.append(
                    {
                        "conflict_id": f"CONF-META-{len(conflicts)+1:03d}",
                        "conflict_type": "metadata_conflict",
                        "target": matched_item["rel_path"],
                        "details": (
                            f"Field '{field}' differs between manifest ({decl[field]}) "
                            f"and file header ({hdr[field]})"
                        ),
                        "sources": [decl.get("_declared_in", ""), matched_item["rel_path"]],
                    }
                )
        if "version_label" in decl:
            rank_info = extract_version_rank(str(decl["version_label"]))
            matched_item["version_rank_hint"] = [rank_info[0], list(rank_info[1]), str(decl["version_label"])]

    # Exact byte-identical duplicates (reading materials only)
    sha_groups: dict[str, list[dict[str, Any]]] = {}
    for item in inventory:
        if item["file_role"] == "reading_material" and item["sha256"]:
            sha_groups.setdefault(item["sha256"], []).append(item)

    exact_duplicates: list[dict[str, Any]] = []
    dup_to_canonical: dict[str, str] = {}
    for sha, grp in sorted(sha_groups.items()):
        if len(grp) < 2:
            continue
        # Prefer file without 'copy' / '(1)' / '_dup' and shorter path
        sorted_grp = sorted(
            grp,
            key=lambda x: (
                1 if re.search(r"(copy|dup|\(\d+\))", x["filename"], re.IGNORECASE) else 0,
                x["rel_path"].count("/"),
                x["rel_path"],
            ),
        )
        canonical = sorted_grp[0]
        dups = sorted_grp[1:]
        for d in dups:
            dup_to_canonical[d["doc_id"]] = canonical["doc_id"]
        exact_duplicates.append(
            {
                "sha256": sha,
                "canonical_doc_id": canonical["doc_id"],
                "canonical_rel_path": canonical["rel_path"],
                "duplicate_doc_ids": [d["doc_id"] for d in dups],
                "duplicate_rel_paths": [d["rel_path"] for d in dups],
            }
        )

    # Version grouping across reading materials (excluding exact duplicates from separate versions)
    reading_items = [i for i in inventory if i["file_role"] == "reading_material"]
    group_buckets: dict[str, tuple[str, list[dict[str, Any]]]] = {}

    for item in reading_items:
        decl = item.get("declared_metadata", {})
        hdr = item.get("header_metadata", {})
        if decl.get("canonical_group"):
            gkey = f"group:{decl['canonical_group']}"
            basis = "declared_canonical_group"
        elif decl.get("doi") or hdr.get("doi"):
            doi = str(decl.get("doi") or hdr.get("doi")).lower().strip()
            gkey = f"doi:{doi}"
            basis = "doi_match"
        elif decl.get("arxiv_id") or hdr.get("arxiv_id"):
            aid = re.sub(r"v\d+$", "", str(decl.get("arxiv_id") or hdr.get("arxiv_id")).lower().strip())
            gkey = f"arxiv:{aid}"
            basis = "arxiv_id_match"
        else:
            gkey = f"stem:{item['normalized_stem']}"
            basis = "normalized_filename_stem"
        bucket = group_buckets.setdefault(gkey, (basis, []))
        bucket[1].append(item)

    # Apply explicit supersedes notes if items landed in different buckets
    supersedes_pairs: dict[str, set[str]] = {}
    for note in admin_info["version_notes"]:
        supersedes_pairs.setdefault(note["newer"], set()).add(note["older"])

    version_relations: list[dict[str, Any]] = []
    doc_canonical_map: dict[str, str] = {}
    doc_version_label: dict[str, str] = {}

    for g_idx, (gkey, (basis, items)) in enumerate(sorted(group_buckets.items()), 1):
        ordered = sorted(
            items,
            key=lambda x: (
                x["version_rank_hint"][0],
                tuple(x["version_rank_hint"][1]),
                0 if x["doc_id"] not in dup_to_canonical else -1,
                x["rel_path"],
            ),
        )
        # Latest non-duplicate version is canonical
        non_dups = [x for x in ordered if x["doc_id"] not in dup_to_canonical]
        canonical_item = non_dups[-1] if non_dups else ordered[-1]
        for x in ordered:
            doc_canonical_map[x["doc_id"]] = canonical_item["doc_id"]
            doc_version_label[x["doc_id"]] = str(x["version_rank_hint"][2])
            x["canonical_doc_id"] = canonical_item["doc_id"]
            x["version_label"] = doc_version_label[x["doc_id"]]
            x["is_exact_duplicate"] = x["doc_id"] in dup_to_canonical

        if len(ordered) > 1:
            version_relations.append(
                {
                    "group_id": f"VERGRP-{g_idx:03d}",
                    "group_key": gkey,
                    "relation_basis": basis,
                    "canonical_doc_id": canonical_item["doc_id"],
                    "canonical_rel_path": canonical_item["rel_path"],
                    "versions": [
                        {
                            "doc_id": x["doc_id"],
                            "rel_path": x["rel_path"],
                            "version_label": doc_version_label[x["doc_id"]],
                            "sha256": x["sha256"],
                            "is_exact_duplicate": x["doc_id"] in dup_to_canonical,
                            "role": "canonical_latest"
                            if x["doc_id"] == canonical_item["doc_id"]
                            else ("exact_duplicate" if x["doc_id"] in dup_to_canonical else "older_or_alternate_version"),
                        }
                        for x in ordered
                    ],
                }
            )

    return {
        "inventory": inventory,
        "exact_duplicates": exact_duplicates,
        "version_relations": version_relations,
        "metadata": admin_info,
        "conflicts": conflicts,
        "errors": errors,
    }
