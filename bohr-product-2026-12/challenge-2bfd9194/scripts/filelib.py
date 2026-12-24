#!/usr/bin/env python3
"""filelib.py - deterministic science file-library organizer, indexer & auditor (challenge-2bfd9194).

All operations are content-hash based and reported honestly:
- Copy-only by default (never modifies or deletes source files).
- Never follows symlinks; captures permission-denied directories via os.walk(onerror=...).
- Extracts content & companion metadata with field-level provenance.
- Reconstructs version chains from admin notes, frontmatter, and strict version tokens
  without falsely merging numbered items (e.g., sample_01 vs sample_02).
- Audits broken links, orphans, malformed BibTeX/RIS/CSV/JSON, and unsafe/corrupt ZIPs.
- Emits verifiable manifests, JSONL provenance ledger, searchable index, CSV catalog,
  recovery plan, handoff report, verified archive.zip, and contract-bound result.json.
"""
import argparse
import csv
import difflib
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.parse
import zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import extractors  # noqa: E402

TYPE_BY_EXT = {
    # Tabular & scientific data
    ".csv": ("data", "text/csv"),
    ".tsv": ("data", "text/tab-separated-values"),
    ".json": ("data", "application/json"),
    ".jsonl": ("data", "application/x-ndjson"),
    ".xml": ("data", "application/xml"),
    ".yaml": ("data", "application/yaml"),
    ".yml": ("data", "application/yaml"),
    ".xlsx": ("data", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".xls": ("data", "application/vnd.ms-excel"),
    ".dat": ("data", "application/octet-stream"),
    ".h5": ("data", "application/x-hdf5"),
    ".hdf5": ("data", "application/x-hdf5"),
    ".nc": ("data", "application/x-netcdf"),
    ".mat": ("data", "application/x-matlab-data"),
    ".parquet": ("data", "application/vnd.apache.parquet"),
    ".fits": ("data", "application/fits"),
    ".cif": ("data", "chemical/x-cif"),
    ".xyz": ("data", "chemical/x-xyz"),
    ".pdb": ("data", "chemical/x-pdb"),
    ".mol": ("data", "chemical/x-mdl-molfile"),
    ".sdf": ("data", "chemical/x-mdl-sdfile"),
    ".fasta": ("data", "text/x-fasta"),
    ".fa": ("data", "text/x-fasta"),
    ".fastq": ("data", "text/x-fastq"),
    ".vcf": ("data", "text/x-vcard"),
    ".mzml": ("data", "application/xml"),
    ".spc": ("data", "application/octet-stream"),
    ".jdx": ("data", "chemical/x-jcamp-dx"),
    # Bibliography
    ".bib": ("bibliography", "application/x-bibtex"),
    ".ris": ("bibliography", "application/x-research-info-systems"),
    ".enw": ("bibliography", "application/x-endnote-refer"),
    ".nbib": ("bibliography", "application/x-nbib"),
    ".csl": ("bibliography", "application/vnd.citationstyles.style+xml"),
    # Documents
    ".md": ("document", "text/markdown"),
    ".txt": ("document", "text/plain"),
    ".rst": ("document", "text/x-rst"),
    ".org": ("document", "text/org"),
    ".pdf": ("document", "application/pdf"),
    ".docx": ("document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".doc": ("document", "application/msword"),
    ".pptx": ("document", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    ".ppt": ("document", "application/vnd.ms-powerpoint"),
    ".tex": ("document", "text/x-tex"),
    ".rtf": ("document", "application/rtf"),
    ".html": ("document", "text/html"),
    ".htm": ("document", "text/html"),
    ".log": ("document", "text/plain"),
    # Scripts & code
    ".py": ("script", "text/x-python"),
    ".sh": ("script", "text/x-shellscript"),
    ".ps1": ("script", "text/x-powershell"),
    ".js": ("script", "text/javascript"),
    ".ts": ("script", "text/typescript"),
    ".r": ("script", "text/x-r"),
    ".ipynb": ("script", "application/x-ipynb+json"),
    ".m": ("script", "text/x-matlab"),
    ".jl": ("script", "text/x-julia"),
    ".cpp": ("script", "text/x-c++src"),
    ".c": ("script", "text/x-csrc"),
    ".h": ("script", "text/x-chdr"),
    ".sql": ("script", "application/sql"),
    # Images & figures
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".tif": ("image", "image/tiff"),
    ".tiff": ("image", "image/tiff"),
    ".svg": ("image", "image/svg+xml"),
    ".eps": ("image", "application/postscript"),
    ".gif": ("image", "image/gif"),
    ".webp": ("image", "image/webp"),
    ".bmp": ("image", "image/bmp"),
    # Archives
    ".zip": ("archive", "application/zip"),
    ".tar": ("archive", "application/x-tar"),
    ".gz": ("archive", "application/gzip"),
    ".tgz": ("archive", "application/gzip"),
    ".bz2": ("archive", "application/x-bzip2"),
    ".xz": ("archive", "application/x-xz"),
    ".7z": ("archive", "application/x-7z-compressed"),
}

CHUNK = 1024 * 1024
YEAR_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2}|2100)(?!\d)")
UNSAFE_FILENAME_RE = re.compile(r'[\x00-\x1f<>:"|?*]')

# Strict version token patterns (NEVER strip bare numbered IDs like sample_01 or fig_2)
VER_NUM_RE = re.compile(
    r"(?i)^(.*?)[_\-\s\.]+(?:v|ver|version|rev|edition|r)[_\-\.]?(\d+(?:\.\d+)*)$"
)
VER_DRAFT_RE = re.compile(r"(?i)^(.*?)[_\-\s]+(draft|wip|初稿|草稿)(?:[_\-\.]?(\d+))?$")
VER_REV_RE = re.compile(r"(?i)^(.*?)[_\-\s]+(revised|revision|updated|mod|修改版|修订版|修正版)(?:[_\-\.]?(\d+))?$")
VER_FINAL_RE = re.compile(r"(?i)^(.*?)[_\-\s]+(final|定稿|最终|最终版|终稿)(?:[_\-\.]?(\d+))?$")
VER_COPY_RE = re.compile(r"(?i)^(.*?)[_\-\s]+(copy|bak|backup|old|副本|备份)(?:[_\-\.]?(\d+))?$")
VER_PAREN_RE = re.compile(r"^(.*?)\s*\((\d+)\)$")
VER_DATE_RE = re.compile(r"^(.*?)[_\-\s]+((?:19|20)\d{2}[-_]?(?:0[1-9]|1[0-2])[-_]?(?:0[1-9]|[12]\d|3[01]))$")

STAGING_DIR_NAMES = {
    "old", "archive", "archives", "backup", "backups", "bak", "draft", "drafts",
    "final", "finals", "current", "new", "legacy", "v1", "v2", "v3", "temp", "tmp",
    "staging", "incoming", "outgoing", "deliverables", "submitted", "revised",
    "history", "versions", "旧版", "归档", "草稿", "备份", "终稿", "定稿", "历史", "修订",
}

EXPLICIT_ROOT_KEYS = (
    "root", "input_root", "source_dir", "library_root", "library_dir",
    "files_dir", "materials_dir", "data_dir", "workspace_dir", "input_dir", "source_root",
    "collection_dir", "collection_root", "docs_dir", "repo_dir", "target_dir",
)
CONVENTIONAL_SUBDIRS = ("files", "materials", "library", "documents", "data", "corpus", "collection", "docs", "papers", "inputs")


def iso_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def sha256_stream(stream):
    h = hashlib.sha256()
    while True:
        b = stream.read(CHUNK)
        if not b:
            break
        h.update(b)
    return h.hexdigest()


def sniff_encoding(path):
    try:
        with open(path, "rb") as f:
            head = f.read(65536)
    except OSError:
        return "unreadable"
    if b"\x00" in head:
        return "binary"
    if head.startswith(b"\xef\xbb\xbf"):
        try:
            head.decode("utf-8-sig")
            return "utf-8-sig"
        except UnicodeDecodeError:
            pass
    try:
        head.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        head.decode("gb18030")
        return "gb18030"
    except UnicodeDecodeError:
        return "non-utf8"


def sanitize_segment(seg):
    cleaned = UNSAFE_FILENAME_RE.sub("_", str(seg)).strip().strip(".")
    if cleaned in ("", ".", ".."):
        return "unspecified"
    return cleaned


def sanitize_filename(name, normalize=False):
    p = Path(name)
    stem, suffix = p.stem, p.suffix
    changed = False
    new_stem = UNSAFE_FILENAME_RE.sub("_", stem).strip()
    new_suffix = UNSAFE_FILENAME_RE.sub("", suffix)
    if normalize:
        new_stem = re.sub(r"\s+", "_", new_stem)
        new_stem = re.sub(r"_+", "_", new_stem).strip("_")
    if new_stem in ("", ".", ".."):
        new_stem = "file"
    candidate = new_stem + new_suffix
    if candidate != name:
        changed = True
    return candidate, changed


def parse_version_info(stem):
    """Extract (base_stem, version_tag, semantic_rank, date_stamp, has_explicit_marker).

    Bare numeric suffixes like `sample_01` or `fig2` are intentionally NOT treated
    as version markers to prevent false version-chain merges.
    """
    s = stem.strip()
    tags = []
    stage_rank = None   # (tier, stage_num) where draft=0, revised=2, final=3
    ver_tuple = None    # numeric tuple from v1 / v2.1 / (2)
    date_stamp = None
    has_marker = False
    is_copy_tag = False

    for _ in range(4):
        matched = False
        m = VER_FINAL_RE.match(s)
        if m and m.group(1).strip():
            s = m.group(1).strip(" _-.")
            num = int(m.group(3)) if m.group(3) else 0
            tags.append(m.group(2) + (m.group(3) or ""))
            stage_rank = max(stage_rank, (3, (num,))) if stage_rank else (3, (num,))
            has_marker = True
            matched = True
            continue
        m = VER_REV_RE.match(s)
        if m and m.group(1).strip():
            s = m.group(1).strip(" _-.")
            num = int(m.group(3)) if m.group(3) else 0
            tags.append(m.group(2) + (m.group(3) or ""))
            stage_rank = max(stage_rank, (2, (num,))) if stage_rank else (2, (num,))
            has_marker = True
            matched = True
            continue
        m = VER_NUM_RE.match(s)
        if m and m.group(1).strip():
            s = m.group(1).strip(" _-.")
            vt = tuple(int(x) for x in m.group(2).split("."))
            tags.append("v" + m.group(2))
            ver_tuple = max(ver_tuple, vt) if ver_tuple else vt
            has_marker = True
            matched = True
            continue
        m = VER_DRAFT_RE.match(s)
        if m and m.group(1).strip():
            s = m.group(1).strip(" _-.")
            num = int(m.group(3)) if m.group(3) else 0
            tags.append(m.group(2) + (m.group(3) or ""))
            stage_rank = max(stage_rank, (0, (num,))) if stage_rank else (0, (num,))
            has_marker = True
            matched = True
            continue
        m = VER_COPY_RE.match(s)
        if m and m.group(1).strip():
            s = m.group(1).strip(" _-.")
            tags.append(m.group(2) + (m.group(3) or ""))
            is_copy_tag = True
            has_marker = True
            matched = True
            continue
        m = VER_PAREN_RE.match(s)
        if m and m.group(1).strip():
            s = m.group(1).strip(" _-.")
            vt = (int(m.group(2)),)
            tags.append(f"({m.group(2)})")
            ver_tuple = max(ver_tuple, vt) if ver_tuple else vt
            has_marker = True
            matched = True
            continue
        m = VER_DATE_RE.match(s)
        if m and m.group(1).strip():
            s = m.group(1).strip(" _-.")
            ds = re.sub(r"[-_]", "", m.group(2))
            date_stamp = ds
            tags.append(ds)
            has_marker = True
            matched = True
            continue
        if not matched:
            break

    # Compose rank preserving BOTH lifecycle tier and numeric version (e.g. final_v2 > final_v1)
    if stage_rank is not None and ver_tuple is not None:
        best_rank = (stage_rank[0], ver_tuple + stage_rank[1])
    elif stage_rank is not None:
        best_rank = stage_rank
    elif ver_tuple is not None:
        best_rank = (1, ver_tuple)
    else:
        best_rank = None

    base = s.casefold() if s else stem.casefold()
    version_tag = "_".join(reversed(tags)) if tags else None
    return {
        "base": base,
        "version_tag": version_tag,
        "rank": best_rank,
        "date_stamp": date_stamp,
        "has_marker": has_marker,
        "is_copy_tag": is_copy_tag,
    }


def walk_root(root, exclude_top_names=None):
    """Yield (rel_path, abs_path, stat_or_None, kind, extra).

    Never follows symlinks and NEVER silently skips unreadable directories
    thanks to os.walk(..., onerror=...).
    """
    root_str = str(root)
    exclude_top_names = set(exclude_top_names or ())
    walk_errors = []

    def on_error(exc):
        err_path = getattr(exc, "filename", None) or root_str
        try:
            rel = os.path.relpath(err_path, root_str).replace(os.sep, "/")
        except ValueError:
            rel = str(err_path).replace("\\", "/")
        walk_errors.append((rel, str(err_path), str(exc)))

    empty_dirs = []
    for dirpath, dirnames, filenames in os.walk(root_str, followlinks=False, onerror=on_error):
        dirnames.sort()
        filenames.sort()
        is_top = os.path.abspath(dirpath) == os.path.abspath(root_str)
        if is_top and exclude_top_names:
            filenames = [f for f in filenames if f not in exclude_top_names]
        # Record symlinks in dirnames before removing from traversal
        for d in list(dirnames):
            full = os.path.join(dirpath, d)
            if os.path.islink(full):
                dirnames.remove(d)
                rel = os.path.relpath(full, root_str).replace(os.sep, "/") + "/"
                target = None
                try:
                    target = os.readlink(full)
                except OSError:
                    pass
                broken = not os.path.exists(full)
                yield rel, full, None, "broken_symlink_dir" if broken else "symlink_dir", {"link_target": target}
        if not dirnames and not filenames and not is_top:
            rel_d = os.path.relpath(dirpath, root_str).replace(os.sep, "/")
            empty_dirs.append(rel_d)
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root_str).replace(os.sep, "/")
            if os.path.islink(full):
                target = None
                try:
                    target = os.readlink(full)
                except OSError:
                    pass
                broken = not os.path.exists(full)
                yield rel, full, None, "broken_symlink" if broken else "symlink", {"link_target": target}
            else:
                try:
                    st = os.stat(full)
                except OSError as exc:
                    yield rel, full, None, "unreadable", {"error": str(exc)}
                    continue
                yield rel, full, st, "file", {}

    for rel, full, msg in walk_errors:
        yield rel, full, None, "permission_denied_dir", {"error": msg}
    for ed in sorted(empty_dirs):
        yield ed, os.path.join(root_str, ed), None, "empty_dir", {}


def scan(root, exclude_top_names=None, extract_content=True):
    """Scan root directory and extract content/companion metadata with provenance."""
    files, skipped, errors, empty_dirs = [], [], [], []
    extracted_artifacts = {
        "bib_records": [],
        "links": [],
        "relations": [],
        "companion_rows": [],
        "diagnostics": [],
    }
    root = Path(root)
    if not root.exists() or not root.is_dir():
        errors.append({
            "path": str(root).replace("\\", "/"),
            "code": "input_missing",
            "message": "input root does not exist or is not a directory",
        })
        return files, skipped, errors, empty_dirs, extracted_artifacts

    for rel, full, st, kind, extra in walk_root(root, exclude_top_names=exclude_top_names):
        if kind == "empty_dir":
            empty_dirs.append(rel)
            continue
        if kind in ("symlink", "symlink_dir", "broken_symlink", "broken_symlink_dir"):
            entry = {
                "path": rel,
                "reason": kind,
                "status": f"skipped_{kind}",
            }
            if extra.get("link_target"):
                entry["link_target"] = extra["link_target"]
            skipped.append(entry)
            continue
        if kind == "permission_denied_dir":
            skipped.append({"path": rel, "reason": "permission_denied_dir", "status": "skipped_permission_denied"})
            errors.append({"path": rel, "code": "permission_denied_dir", "message": extra.get("error", "permission denied")})
            continue
        if kind == "unreadable":
            skipped.append({"path": rel, "reason": "unreadable", "status": "skipped_unreadable"})
            errors.append({"path": rel, "code": "unreadable", "message": extra.get("error", "stat failed")})
            continue

        ext = Path(rel).suffix.lower()
        try:
            digest = sha256_file(full)
        except OSError as exc:
            skipped.append({"path": rel, "reason": "unreadable", "status": "skipped_unreadable"})
            errors.append({"path": rel, "code": "unreadable", "message": str(exc)})
            continue

        ftype, mime = TYPE_BY_EXT.get(ext, ("other", "application/octet-stream"))
        enc = sniff_encoding(full)
        perm_oct = oct(st.st_mode & 0o777)
        vinfo = parse_version_info(Path(rel).stem)

        entry = {
            "path": rel,
            "size": st.st_size,
            "sha256": digest,
            "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "permissions": perm_oct,
            "depth": rel.count("/"),
            "ext": ext,
            "file_type": ftype,
            "mime": mime,
            "encoding": enc,
            "metadata": {},
            "metadata_sources": {},
            "diagnostics": [],
            "_vinfo": vinfo,
            "_abs_path": str(full),
        }
        if vinfo["version_tag"]:
            entry["metadata"]["version"] = vinfo["version_tag"]
            entry["metadata_sources"]["version"] = f"filename:version_token:{rel}"

        if extract_content:
            _run_content_extractors(entry, full, rel, ext, extracted_artifacts)

        files.append(entry)

    files.sort(key=lambda e: e["path"])
    return files, skipped, errors, sorted(empty_dirs), extracted_artifacts


def _run_content_extractors(entry, full_path, rel_path, ext, acc):
    """Run format-appropriate extractors and attach diagnostics with provenance."""
    if ext == ".md":
        md = extractors.extract_markdown(full_path, rel_path)
        for k, v in md["fields"].items():
            entry["metadata"][k] = v
            entry["metadata_sources"][k] = md["field_sources"][k]
        acc["links"].extend(md["links"])
        acc["relations"].extend(md["relations"])
        for d in md["diagnostics"]:
            d_rec = dict(d, path=rel_path)
            entry["diagnostics"].append(d_rec)
            acc["diagnostics"].append(d_rec)
        # Also parse admin notes in markdown files
        an = extractors.extract_admin_notes(full_path, rel_path)
        acc["relations"].extend(an["relations"])
        acc["links"].extend(an["links"])
    elif ext in (".txt", ".rst", ".log", ".org"):
        an = extractors.extract_admin_notes(full_path, rel_path)
        acc["relations"].extend(an["relations"])
        acc["links"].extend(an["links"])
    elif ext == ".bib":
        bib = extractors.extract_bibtex(full_path, rel_path)
        for k, v in bib["fields"].items():
            entry["metadata"][k] = v
            entry["metadata_sources"][k] = bib["field_sources"][k]
        acc["bib_records"].extend(bib["records"])
        acc["links"].extend(bib["links"])
        for d in bib["diagnostics"]:
            d_rec = dict(d, path=rel_path)
            entry["diagnostics"].append(d_rec)
            acc["diagnostics"].append(d_rec)
    elif ext == ".ris":
        ris = extractors.extract_ris(full_path, rel_path)
        for k, v in ris["fields"].items():
            entry["metadata"][k] = v
            entry["metadata_sources"][k] = ris["field_sources"][k]
        acc["bib_records"].extend(ris["records"])
        acc["links"].extend(ris["links"])
        for d in ris["diagnostics"]:
            d_rec = dict(d, path=rel_path)
            entry["diagnostics"].append(d_rec)
            acc["diagnostics"].append(d_rec)
    elif ext == ".pdf":
        pdf = extractors.extract_pdf(full_path, rel_path)
        if pdf.get("extractor"):
            entry["metadata"]["pdf_extractor"] = pdf["extractor"]
            entry["metadata_sources"]["pdf_extractor"] = f"tool:{pdf['extractor']}"
        for k, v in pdf["fields"].items():
            entry["metadata"][k] = v
            entry["metadata_sources"][k] = pdf["field_sources"][k]
        for d in pdf["diagnostics"]:
            d_rec = dict(d, path=rel_path)
            entry["diagnostics"].append(d_rec)
            acc["diagnostics"].append(d_rec)
    elif ext in (".csv", ".tsv", ".json", ".yaml", ".yml"):
        ct = extractors.extract_companion_table(full_path, rel_path, ext)
        if ct["is_companion_table"]:
            entry["metadata"]["is_companion_metadata"] = True
            entry["metadata_sources"]["is_companion_metadata"] = f"content:schema_match:{rel_path}"
        acc["companion_rows"].extend(ct["row_metadata"])
        acc["relations"].extend(ct["relations"])
        acc["links"].extend(ct["links"])
        for d in ct["diagnostics"]:
            d_rec = dict(d, path=rel_path)
            entry["diagnostics"].append(d_rec)
            acc["diagnostics"].append(d_rec)
    elif ext == ".zip":
        zi = extractors.inspect_zip_archive(full_path, rel_path)
        entry["metadata"]["archive_member_count"] = len(zi["members"])
        entry["metadata_sources"]["archive_member_count"] = f"content:zip_inspect:{rel_path}"
        entry["metadata"]["archive_safe_to_unpack"] = zi["safe_to_unpack"]
        entry["metadata_sources"]["archive_safe_to_unpack"] = f"content:zip_inspect:{rel_path}"
        entry["_zip_info"] = zi
        for d in zi["diagnostics"]:
            d_rec = dict(d, path=rel_path)
            entry["diagnostics"].append(d_rec)
            acc["diagnostics"].append(d_rec)


def _build_file_lookup(files):
    by_path = {e["path"]: e for e in files}
    by_lower = {e["path"].casefold(): e for e in files}
    by_name = {}
    by_stem = {}
    for e in files:
        name_cf = Path(e["path"]).name.casefold()
        by_name.setdefault(name_cf, []).append(e)
        stem_cf = Path(e["path"]).stem.casefold()
        by_stem.setdefault(stem_cf, []).append(e)
    return by_path, by_lower, by_name, by_stem


def resolve_ref_to_file(raw_ref, files_lookup, alias_map=None, source_file=None):
    """Resolve a path/name/alias reference to a concrete ingested file path, or None."""
    if not raw_ref:
        return None
    by_path, by_lower, by_name, by_stem = files_lookup
    alias_map = alias_map or {}

    def _try_one(ref_str):
        raw_norm = str(ref_str).strip().replace("\\", "/")
        if not raw_norm:
            return None
        # Relative resolution FIRST so '../' is preserved (never use .lstrip('./') which eats '../'!)
        if source_file:
            parent = os.path.dirname(source_file)
            joined = os.path.normpath(os.path.join(parent, raw_norm)).replace("\\", "/")
            joined = re.sub(r"^(?:\./)+", "", joined)
            if joined in by_path:
                return joined
            if joined.casefold() in by_lower:
                return by_lower[joined.casefold()]["path"]
        norm = re.sub(r"^(?:\./)+", "", raw_norm).lstrip("/")
        if not norm:
            return None
        if norm in by_path:
            return norm
        if norm.casefold() in by_lower:
            return by_lower[norm.casefold()]["path"]
        base = Path(norm).name.casefold()
        if base in by_name and len(by_name[base]) == 1:
            return by_name[base][0]["path"]
        if "." not in Path(norm).name:
            stem = Path(norm).stem.casefold()
            if stem in by_stem and len(by_stem[stem]) == 1:
                return by_stem[stem][0]["path"]
        return None

    def _try(ref):
        hit = _try_one(ref)
        if hit:
            return hit
        unquoted = urllib.parse.unquote(str(ref))
        if unquoted != str(ref):
            return _try_one(unquoted)
        return None

    direct = _try(raw_ref)
    if direct:
        return direct
    # Follow alias chain (up to 4 hops)
    cur = urllib.parse.unquote(str(raw_ref).strip()).replace("\\", "/")
    seen = {cur.casefold()}
    for _ in range(4):
        nxt = alias_map.get(cur) or alias_map.get(cur.casefold()) or alias_map.get(Path(cur).name.casefold())
        if not nxt or nxt.casefold() in seen:
            break
        seen.add(nxt.casefold())
        hit = _try(nxt)
        if hit:
            return hit
        cur = nxt
    return None


def reconcile_metadata(files, extracted, case):
    """Merge companion tables, alias maps, and case defaults with strict provenance."""
    options = case.get("options") or {}
    alias_map = {}
    alias_records = []

    # 1. Case-level aliases (support both {old: new} dict and [{alias/from/old, target/to/new}] list)
    case_aliases = case.get("aliases")
    if isinstance(case_aliases, dict):
        for k, v in case_aliases.items():
            if k and v:
                alias_map[str(k)] = str(v)
                alias_map[str(k).casefold()] = str(v)
                alias_records.append({"alias": str(k), "target": str(v), "evidence": "case.json#aliases"})
    elif isinstance(case_aliases, list):
        for item in case_aliases:
            if not isinstance(item, dict):
                continue
            k = item.get("alias") or item.get("from") or item.get("old") or item.get("source")
            v = item.get("target") or item.get("to") or item.get("new") or item.get("canonical")
            if k and v:
                alias_map[str(k)] = str(v)
                alias_map[str(k).casefold()] = str(v)
                alias_records.append({"alias": str(k), "target": str(v), "evidence": "case.json#aliases"})

    # 2. Extracted alias / rename relations
    for rel in extracted["relations"]:
        if rel["type"] in ("alias", "renamed_to") and rel.get("source") and rel.get("target"):
            src, tgt = str(rel["source"]), str(rel["target"])
            alias_map.setdefault(src, tgt)
            alias_map.setdefault(src.casefold(), tgt)
            alias_records.append({"alias": src, "target": tgt, "evidence": rel["evidence"]})

    lookup = _build_file_lookup(files)
    by_path = lookup[0]

    # 3. Merge companion metadata rows (never overwrite frontmatter; fill missing or upgrade heuristic/filename fields)
    for row in extracted["companion_rows"]:
        resolved = resolve_ref_to_file(row["target_ref"], lookup, alias_map, source_file=row.get("source_file"))
        if not resolved or resolved not in by_path:
            continue
        entry = by_path[resolved]
        for k, v in row["fields"].items():
            cur_src = entry["metadata_sources"].get(k, "")
            # Priority: frontmatter > companion_table > bibtex/ris/pdf_info > pdf_text/md_heading > filename > mtime
            if not cur_src or cur_src.startswith(("filename:", "filesystem:", "content:pdf_text:", "content:md_heading:")):
                entry["metadata"][k] = v
                entry["metadata_sources"][k] = row["field_sources"][k]

    # 4. Mark deprecated files from admin notes
    for rel in extracted["relations"]:
        if rel["type"] == "deprecated" and rel.get("source"):
            resolved = resolve_ref_to_file(rel["source"], lookup, alias_map, source_file=rel.get("source_file"))
            if resolved and resolved in by_path:
                entry = by_path[resolved]
                entry["metadata"]["lifecycle_status"] = "deprecated"
                entry["metadata_sources"]["lifecycle_status"] = rel["evidence"]

    # 5. Resolve canonical project, year, retention_policy, access_scope, source_origin
    default_project = case.get("default_project") or options.get("default_project")
    default_retention = options.get("retention_policy") or case.get("retention_policy")
    default_access = options.get("access_scope") or case.get("access_scope")

    for e in files:
        meta = e["metadata"]
        srcs = e["metadata_sources"]
        parts = e["path"].split("/")
        if "project" not in meta or not meta["project"]:
            if len(parts) > 1:
                meta["project"] = parts[0]
                srcs["project"] = "filesystem:top_dir"
            elif default_project:
                meta["project"] = str(default_project)
                srcs["project"] = "case:default_project"
            else:
                meta["project"] = "root"
                srcs["project"] = "fallback:root"
        if "year" not in meta or not meta["year"]:
            m = YEAR_RE.search(Path(e["path"]).stem)
            if m:
                meta["year"] = m.group(1)
                srcs["year"] = "filename:year_regex"
            else:
                meta["year"] = e["mtime"][:4]
                srcs["year"] = "filesystem:mtime_fallback"
        if "retention_policy" not in meta and default_retention:
            meta["retention_policy"] = str(default_retention)
            srcs["retention_policy"] = "case:options"
        if "access_scope" not in meta and default_access:
            meta["access_scope"] = str(default_access)
            srcs["access_scope"] = "case:options"
        if "source_origin" not in meta:
            meta["source_origin"] = e["path"]
            srcs["source_origin"] = "filesystem:input_root"

    return alias_map, alias_records


def group_duplicates(files):
    """Exact byte-identical duplicate groups by SHA-256."""
    groups = {}
    for e in files:
        groups.setdefault(e["sha256"], []).append(e)
    return {k: sorted(v, key=lambda x: (x["mtime"], x["path"])) for k, v in groups.items() if len(v) > 1}


def find_metadata_duplicates(files, bib_records):
    """Detect non-byte-identical records/files sharing a DOI or normalized title+year."""
    doi_map = {}
    for e in files:
        doi = e["metadata"].get("doi")
        if doi:
            doi_map.setdefault(str(doi).lower(), []).append({"kind": "file", "path": e["path"], "sha256": e["sha256"]})
    for r in bib_records:
        if r.get("doi"):
            doi_map.setdefault(str(r["doi"]).lower(), []).append({
                "kind": "bib_record", "path": r["source_file"], "line": r["line"], "citekey": r.get("citekey"),
            })
    near_dupes = []
    for doi, items in sorted(doi_map.items()):
        # Only flag if multiple distinct files/records refer to the same DOI
        if len(items) > 1:
            unique_hashes = {x.get("sha256") for x in items if x.get("sha256")}
            if len(unique_hashes) > 1 or any(x["kind"] == "bib_record" for x in items):
                near_dupes.append({"match_type": "doi", "key": doi, "items": items})
    return near_dupes


def diff_summary(a, b):
    out = {
        "from": a["path"],
        "to": b["path"],
        "size_delta": b["size"] - a["size"],
        "identical": a["sha256"] == b["sha256"],
    }
    if a["encoding"] in ("utf-8", "utf-8-sig", "gb18030") and b["encoding"] in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            enc_a = "utf-8-sig" if a["encoding"] == "utf-8-sig" else ("gb18030" if a["encoding"] == "gb18030" else "utf-8")
            enc_b = "utf-8-sig" if b["encoding"] == "utf-8-sig" else ("gb18030" if b["encoding"] == "gb18030" else "utf-8")
            ta = Path(a["_abs_path"]).read_text(encoding=enc_a, errors="replace").splitlines()
            tb = Path(b["_abs_path"]).read_text(encoding=enc_b, errors="replace").splitlines()
            diff = list(difflib.unified_diff(ta, tb, fromfile=a["path"], tofile=b["path"], lineterm=""))
            added = sum(1 for l in diff if l.startswith("+") and not l.startswith("+++"))
            removed = sum(1 for l in diff if l.startswith("-") and not l.startswith("---"))
            hunks = sum(1 for l in diff if l.startswith("@@"))
            preview = [l for l in diff if l.startswith(("@@", "+", "-")) and not l.startswith(("+++", "---"))][:10]
            out["text_diff"] = {
                "added_lines": added,
                "removed_lines": removed,
                "hunks": hunks,
                "preview": preview,
            }
        except OSError as exc:
            out["text_diff"] = {"error": str(exc)}
    return out


def build_versions(files, extracted, alias_map):
    """Build version chains combining Tier-1 explicit edges and Tier-2 strict version tokens."""
    lookup = _build_file_lookup(files)
    by_path = lookup[0]

    # Collect Tier-1 directed edges: old_path -> new_path (meaning new_path supersedes old_path)
    explicit_edges = []
    for rel in extracted["relations"]:
        if rel["type"] in ("supersedes", "renamed_to") and rel.get("source") and rel.get("target"):
            src_file = rel.get("source_file")
            src_p = resolve_ref_to_file(rel["source"], lookup, alias_map, source_file=src_file)
            tgt_p = resolve_ref_to_file(rel["target"], lookup, alias_map, source_file=src_file)
            if src_p and tgt_p and src_p != tgt_p:
                explicit_edges.append({
                    "from": src_p,
                    "to": tgt_p,
                    "type": rel["type"],
                    "evidence": rel["evidence"],
                })

    # Union-Find over file paths to fuse Tier-1 edges + Tier-2 explicit-version-token groups
    parent = {e["path"]: e["path"] for e in files}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # Tier-2 grouping: group by (effective_project, base, ext) ONLY if at least one member has an explicit version marker.
    # Lifecycle/staging top-level directories (drafts/, final/, old/, archive/, backup/) collapse to a shared scope
    # unless an explicit content/companion project metadata value distinguishes them.
    t2_buckets = {}
    for e in files:
        proj = str(e["metadata"].get("project") or "root")
        proj_src = e["metadata_sources"].get("project", "")
        if proj_src == "filesystem:top_dir" and proj.casefold() in STAGING_DIR_NAMES:
            eff_proj = "__staging_shared__"
        elif proj_src == "fallback:root":
            eff_proj = "__staging_shared__"
        else:
            eff_proj = proj
        base = e["_vinfo"]["base"]
        t2_buckets.setdefault((eff_proj, base, e["ext"]), []).append(e)

    bucket_evidence = {}
    for (proj, base, ext), items in t2_buckets.items():
        if len(items) < 2:
            continue
        if not any(x["_vinfo"]["has_marker"] for x in items):
            continue
        # If grouping is ONLY due to date stamps and no non-date marker, still valid because base matches
        first = items[0]["path"]
        for it in items[1:]:
            union(first, it["path"])
        for it in items:
            bucket_evidence.setdefault(it["path"], set()).add("filename_version_pattern")

    # Tier-1 edges fuse even across directories or renamed stems!
    for ed in explicit_edges:
        union(ed["from"], ed["to"])
        bucket_evidence.setdefault(ed["from"], set()).add(ed["evidence"])
        bucket_evidence.setdefault(ed["to"], set()).add(ed["evidence"])

    # Collect components of size >= 2
    comps = {}
    for e in files:
        r = find(e["path"])
        comps.setdefault(r, []).append(e)

    chains = []
    anomalies = []
    for root_key, items in sorted(comps.items(), key=lambda kv: min(x["path"] for x in kv[1])):
        if len(items) < 2:
            continue
        comp_paths = {x["path"] for x in items}
        comp_edges = [ed for ed in explicit_edges if ed["from"] in comp_paths and ed["to"] in comp_paths]

        def semantic_sort_key(e):
            vi = e["_vinfo"]
            # Order: draft/copy (0) -> v1/v2 (1) -> revised (2) -> final (3); unmarked base before v2/final if draft-less
            if vi["rank"] is not None:
                tier, nums = vi["rank"]
                rank_key = (tier, nums)
            elif vi["is_copy_tag"]:
                rank_key = (0, (0,))
            elif vi["date_stamp"]:
                rank_key = (1, (int(vi["date_stamp"]),))
            else:
                # Base file without suffix (e.g. report.md alongside report_v2.md or report_final.md):
                # Treat as initial v0/v1 baseline unless mtime/admin note says otherwise.
                rank_key = (0, (1,))
            return (rank_key, vi["date_stamp"] or "", e["mtime"], e["path"])

        # Topological sort if Tier-1 edges exist, using semantic_sort_key as tiebreaker
        ordered = []
        cycle_detected = False
        if comp_edges:
            indeg = {p: 0 for p in comp_paths}
            adj = {p: [] for p in comp_paths}
            for ed in comp_edges:
                adj[ed["from"]].append(ed["to"])
                indeg[ed["to"]] += 1
            ready = [by_path[p] for p, d in indeg.items() if d == 0]
            while ready:
                ready.sort(key=semantic_sort_key)
                cur = ready.pop(0)
                ordered.append(cur)
                for nxt in adj[cur["path"]]:
                    indeg[nxt] -= 1
                    if indeg[nxt] == 0:
                        ready.append(by_path[nxt])
            if len(ordered) < len(items):
                cycle_detected = True
                rem = sorted([x for x in items if x not in ordered], key=semantic_sort_key)
                ordered.extend(rem)
                anomalies.append({
                    "code": "version_cycle_conflict",
                    "paths": [x["path"] for x in items],
                    "message": "cycle detected in explicit supersedes relations; fell back to semantic/mtime order",
                })
        else:
            has_any_rank = any(x["_vinfo"]["rank"] is not None or x["_vinfo"]["date_stamp"] is not None for x in items)
            if has_any_rank:
                ordered = sorted(items, key=semantic_sort_key)
            else:
                ordered = sorted(items, key=lambda x: (x["mtime"], x["path"]))

        # Build chain records and detect mtime-vs-version inversions
        chain_versions = []
        inversions = []
        for i, e in enumerate(ordered):
            prev = ordered[i - 1] if i else None
            mtime_inverted = False
            if prev is not None and e["mtime"] < prev["mtime"]:
                # Check if ordering came from explicit edge or explicit semantic/date rank
                cur_rk = semantic_sort_key(e)[0]
                prev_rk = semantic_sort_key(prev)[0]
                both_explicit = (
                    (e["_vinfo"]["rank"] is not None or e["_vinfo"]["date_stamp"] is not None or e["_vinfo"]["is_copy_tag"])
                    and (prev["_vinfo"]["rank"] is not None or prev["_vinfo"]["date_stamp"] is not None or prev["_vinfo"]["is_copy_tag"])
                )
                has_explicit = bool(comp_edges) or (both_explicit and cur_rk > prev_rk)
                if has_explicit:
                    mtime_inverted = True
                    inv = {
                        "code": "mtime_version_inversion",
                        "older_version": prev["path"],
                        "older_mtime": prev["mtime"],
                        "newer_version": e["path"],
                        "newer_mtime": e["mtime"],
                        "message": f"{e['path']} supersedes {prev['path']} semantically/administratively but has older mtime",
                    }
                    inversions.append(inv)
                    anomalies.append(inv)
            chain_versions.append({
                "order": i + 1,
                "path": e["path"],
                "sha256": e["sha256"],
                "size": e["size"],
                "mtime": e["mtime"],
                "version_tag": e["_vinfo"]["version_tag"],
                "supersedes": prev["path"] if prev else None,
                "is_latest": i == len(ordered) - 1,
                "changed": (prev["sha256"] != e["sha256"]) if prev else None,
                "mtime_inverted": mtime_inverted,
            })

        diffs = [diff_summary(a, b) for a, b in zip(ordered, ordered[1:])]
        ev_set = sorted({ev for x in ordered for ev in bucket_evidence.get(x["path"], set())})
        chains.append({
            "project": ordered[-1]["metadata"].get("project", "root"),
            "base": ordered[0]["_vinfo"]["base"],
            "evidence_sources": ev_set,
            "explicit_edges": comp_edges,
            "is_content_identical": len({e["sha256"] for e in ordered}) == 1,
            "cycle_detected": cycle_detected,
            "mtime_inversions": inversions,
            "latest_path": ordered[-1]["path"],
            "versions": chain_versions,
            "diffs": diffs,
        })
    return chains, anomalies


def audit_links_and_orphans(files, skipped, extracted, alias_map, empty_dirs=None):
    """Check every extracted link against actual ingested files and detect orphans."""
    lookup = _build_file_lookup(files)
    all_paths = [e["path"] for e in files]
    # Build set of valid relative directory paths so links to existing directories aren't falsely flagged broken
    valid_dirs = set()
    for p in all_paths:
        parts = p.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            valid_dirs.add("/".join(parts[:i]).casefold())
    for ed in (empty_dirs or []):
        valid_dirs.add(str(ed).strip("/").casefold())

    resolved_links = []
    broken_links = []
    referenced_paths = set()

    for lnk in extracted["links"]:
        raw = lnk["raw_target"]
        hit = resolve_ref_to_file(raw, lookup, alias_map, source_file=lnk["source_file"])
        if hit:
            referenced_paths.add(hit)
            resolved_links.append({
                "source_file": lnk["source_file"],
                "line": lnk["line"],
                "kind": lnk["kind"],
                "raw_target": raw,
                "resolved_path": hit,
            })
        else:
            # Check whether raw_target resolves to a valid existing directory inside root
            raw_dir_cand = urllib.parse.unquote(str(raw)).strip().replace("\\", "/")
            dir_parent = os.path.dirname(lnk["source_file"])
            joined_dir = os.path.normpath(os.path.join(dir_parent, raw_dir_cand)).replace("\\", "/")
            joined_dir = re.sub(r"^(?:\./)+", "", joined_dir).strip("/")
            direct_dir = re.sub(r"^(?:\./)+", "", raw_dir_cand).strip("/")
            if joined_dir.casefold() in valid_dirs or direct_dir.casefold() in valid_dirs:
                resolved_links.append({
                    "source_file": lnk["source_file"],
                    "line": lnk["line"],
                    "kind": lnk["kind"],
                    "raw_target": raw,
                    "resolved_path": (joined_dir if joined_dir.casefold() in valid_dirs else direct_dir) + "/",
                })
                continue
            # Generate deterministic recovery suggestions (closest basename/stem match)
            raw_name = Path(urllib.parse.unquote(raw).replace("\\", "/")).name
            candidates = difflib.get_close_matches(raw_name, [Path(p).name for p in all_paths], n=3, cutoff=0.6)
            suggested_paths = [p for p in all_paths if Path(p).name in candidates][:3]
            broken_links.append({
                "source_file": lnk["source_file"],
                "line": lnk["line"],
                "kind": lnk["kind"],
                "raw_target": raw,
                "reason": "target_not_found",
                "recovery_suggestions": suggested_paths,
            })

    # Include broken symlinks as broken links
    for s in skipped:
        if s["reason"] in ("broken_symlink", "broken_symlink_dir"):
            broken_links.append({
                "source_file": s["path"],
                "line": None,
                "kind": s["reason"],
                "raw_target": s.get("link_target", ""),
                "reason": "broken_symlink",
                "recovery_suggestions": [],
            })

    # Files that act as index/metadata/note hubs are excluded from orphan warnings
    hub_files = {lnk["source_file"] for lnk in extracted["links"]}
    orphan_files = []
    if extracted["links"]:
        for e in files:
            if e["path"] not in referenced_paths and e["path"] not in hub_files and not e["metadata"].get("is_companion_metadata"):
                orphan_files.append(e["path"])

    return {
        "resolved_count": len(resolved_links),
        "broken_count": len(broken_links),
        "broken_links": broken_links,
        "resolved_links": resolved_links,
        "orphan_count": len(orphan_files),
        "orphan_files": sorted(orphan_files),
    }


def layout_path(entry, layout, normalize_names=False):
    tokens = [t for t in re.split(r"[/\\]+", layout) if t]
    meta = entry["metadata"]
    parts = []
    for t in tokens:
        if t == "project":
            parts.append(sanitize_segment(meta.get("project") or "root"))
        elif t == "year":
            parts.append(sanitize_segment(meta.get("year") or entry["mtime"][:4]))
        elif t == "type":
            parts.append(sanitize_segment(entry["file_type"]))
        elif t == "ext":
            parts.append(sanitize_segment(entry["ext"].lstrip(".") or "noext"))
        elif t == "access":
            parts.append(sanitize_segment(meta.get("access_scope") or "unspecified"))
        else:
            parts.append(sanitize_segment(t))
    orig_name = Path(entry["path"]).name
    safe_name, renamed_for_safety = sanitize_filename(orig_name, normalize=normalize_names)
    return "/".join(parts + [safe_name]), renamed_for_safety


def _shorten_target_if_needed(target, sha256, extra_tag="", max_name_bytes=160, max_rel_chars=180):
    """Deterministically shorten long basenames/relative paths by UTF-8 byte length."""
    p = Path(target)
    if len(p.name.encode("utf-8")) <= max_name_bytes and len(target) <= max_rel_chars:
        return target, False
    suffix_tag = f"{extra_tag}__{sha256[:8]}{p.suffix}"
    trimmed = p.stem
    while len((trimmed + suffix_tag).encode("utf-8")) > 120 and len(trimmed) > 8:
        trimmed = trimmed[:-1]
    new_name = trimmed + suffix_tag
    return str(p.with_name(new_name)).replace("\\", "/"), True


def plan_layout(files, layout, dupe_groups, drop_duplicates, normalize_names=False):
    dup_of = {}
    for h, items in dupe_groups.items():
        for e in items[1:]:
            dup_of[e["path"]] = items[0]["path"]
    ops = []
    used = {}  # target_lower -> (sha256, source_path)
    dup_counter = {}

    for e in sorted(files, key=lambda x: (x["mtime"], x["path"])):
        target, renamed_for_safety = layout_path(e, layout, normalize_names=normalize_names)
        target, renamed_for_length = _shorten_target_if_needed(target, e["sha256"])
        op = {
            "source": e["path"],
            "target": target,
            "sha256": e["sha256"],
            "action": "copy",
            "status": "planned",
            "duplicate_of": dup_of.get(e["path"]),
            "renamed_for_conflict": False,
            "renamed_for_duplicate": False,
            "renamed_for_safety": renamed_for_safety,
            "renamed_for_length": renamed_for_length,
        }
        if op["duplicate_of"] and drop_duplicates:
            op["action"] = "skip"
            op["status"] = "duplicate_skipped"
            ops.append(op)
            continue

        tkey = target.casefold()
        if tkey in used:
            prev_sha, prev_src = used[tkey]
            p = Path(target)
            if prev_sha != e["sha256"]:
                # Different content, same target filename -> NEVER overwrite!
                stem = p.stem + "__" + e["sha256"][:8]
                target = str(p.with_name(stem + p.suffix)).replace("\\", "/")
                target, rl2 = _shorten_target_if_needed(target, e["sha256"])
                idx = 2
                while target.casefold() in used:
                    tp = Path(target)
                    target = str(tp.with_name(f"{tp.stem}_{idx}{tp.suffix}")).replace("\\", "/")
                    idx += 1
                op["target"] = target
                op["renamed_for_conflict"] = True
                op["renamed_for_length"] = op["renamed_for_length"] or rl2
                op["conflict_with"] = [prev_src]
                op["status"] = "conflict_renamed"
            else:
                # Identical content mapped to same target under keep_all -> preserve as distinct copy
                dup_counter[tkey] = dup_counter.get(tkey, 1) + 1
                n = dup_counter[tkey]
                dup_tag = f"__dup{n}"
                stem = f"{p.stem}{dup_tag}__{e['sha256'][:8]}"
                target = str(p.with_name(stem + p.suffix)).replace("\\", "/")
                target, rl2 = _shorten_target_if_needed(target, e["sha256"], extra_tag=dup_tag)
                while target.casefold() in used:
                    n += 1
                    dup_counter[tkey] = n
                    dup_tag = f"__dup{n}"
                    target, rl2 = _shorten_target_if_needed(str(p.with_name(f"{p.stem}{dup_tag}__{e['sha256'][:8]}{p.suffix}")).replace("\\", "/"), e["sha256"], extra_tag=dup_tag)
                op["target"] = target
                op["renamed_for_duplicate"] = True
                op["renamed_for_length"] = op["renamed_for_length"] or rl2
                op["status"] = "duplicate_renamed"

        used[op["target"].casefold()] = (e["sha256"], e["path"])
        ops.append(op)
    return ops


def apply_ops(ops, root, out_dir, ledger_events):
    root, out_dir = Path(root), Path(out_dir)
    done = []
    used_applied = set()
    for op in ops:
        if op["status"] == "duplicate_skipped":
            ledger_events.append({
                "ts": iso_now(), "stage": "organize", "action": "skip_duplicate",
                "source": op["source"], "target": op["target"],
                "sha256": op["sha256"], "duplicate_of": op["duplicate_of"], "status": "duplicate_skipped",
            })
            done.append(op)
            continue
        src = root / op["source"]
        dst = out_dir / "organized" / op["target"]
        if len(str(dst)) > 235 or len(dst.name.encode("utf-8")) > 200:
            dup_m = re.search(r"(__dup\d+)", Path(op["target"]).stem)
            extra_tag = dup_m.group(1) if dup_m else ""
            new_rel, _ = _shorten_target_if_needed(op["target"], op["sha256"], extra_tag=extra_tag, max_name_bytes=100, max_rel_chars=100)
            idx = 2
            while new_rel.casefold() in used_applied:
                tp = Path(new_rel)
                new_rel = str(tp.with_name(f"{tp.stem}_{idx}{tp.suffix}")).replace("\\", "/")
                idx += 1
            op["target"] = new_rel
            op["renamed_for_length"] = True
            dst = out_dir / "organized" / op["target"]
        used_applied.add(op["target"].casefold())
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                existing_sha = sha256_file(dst)
                if existing_sha == op["sha256"]:
                    op["status"] = "already_present"
                    op["verified_sha256"] = existing_sha
                    ledger_events.append({
                        "ts": iso_now(), "stage": "organize", "action": "verify_existing",
                        "source": op["source"], "target": op["target"],
                        "sha256": op["sha256"], "verified_sha256": existing_sha, "status": "already_present",
                    })
                    done.append(op)
                    continue
                op["status"] = "conflict_unresolved"
                op["error"] = "target exists with different content"
                ledger_events.append({
                    "ts": iso_now(), "stage": "organize", "action": "copy",
                    "source": op["source"], "target": op["target"],
                    "sha256": op["sha256"], "status": "conflict_unresolved", "error": op["error"],
                })
                done.append(op)
                continue
            shutil.copy2(src, dst)
            verified_sha = sha256_file(dst)
            op["verified_sha256"] = verified_sha
            if verified_sha != op["sha256"]:
                op["status"] = "verify_failed"
                op["error"] = f"post-copy hash mismatch: expected {op['sha256']}, got {verified_sha}"
            elif op.get("renamed_for_conflict"):
                op["status"] = "conflict_renamed"
            elif op.get("renamed_for_duplicate"):
                op["status"] = "duplicate_renamed"
            else:
                op["status"] = "done"
            ledger_events.append({
                "ts": iso_now(), "stage": "organize", "action": "copy_and_verify",
                "source": op["source"], "target": op["target"],
                "sha256": op["sha256"], "verified_sha256": verified_sha, "status": op["status"],
            })
        except OSError as exc:
            op["status"] = "failed"
            op["error"] = str(exc)
            ledger_events.append({
                "ts": iso_now(), "stage": "organize", "action": "copy",
                "source": op["source"], "target": op["target"],
                "sha256": op["sha256"], "status": "failed", "error": str(exc),
            })
        done.append(op)
    return done


def unpack_safe_archives(files, out_dir, ledger_events):
    """Safely unpack validated .zip archives into out_dir/unpacked/ when explicitly requested."""
    results = []
    out_dir = Path(out_dir).resolve()
    unpack_base = out_dir / "unpacked"
    for e in files:
        if e["ext"] != ".zip":
            continue
        zi = e.get("_zip_info") or {}
        if not zi.get("safe_to_unpack"):
            rec = {
                "source": e["path"],
                "status": "refused_unsafe_or_corrupt",
                "diagnostics": zi.get("diagnostics", []),
                "extracted_files": [],
            }
            results.append(rec)
            ledger_events.append({
                "ts": iso_now(), "stage": "unpack", "action": "refuse_archive",
                "source": e["path"], "status": rec["status"],
            })
            continue
        dest_dir = unpack_base / sanitize_segment(Path(e["path"]).stem + "__" + e["sha256"][:8])
        dest_dir.mkdir(parents=True, exist_ok=True)
        extracted_list = []
        try:
            with zipfile.ZipFile(e["_abs_path"], "r") as zf:
                for m in zi.get("members", []):
                    if m["is_dir"] or m["unsafe_path"]:
                        continue
                    rel_member = m["name"].replace("\\", "/").lstrip("/")
                    dest_root = dest_dir.resolve()
                    target = (dest_root / rel_member).resolve()
                    try:
                        if os.path.commonpath([str(dest_root), str(target)]) != str(dest_root):
                            continue
                    except ValueError:
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(m["name"], "r") as src_f, open(target, "wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f, CHUNK)
                    extracted_list.append({
                        "member": rel_member,
                        "path": str(target.relative_to(out_dir)).replace("\\", "/"),
                        "sha256": sha256_file(target),
                        "size": target.stat().st_size,
                    })
            rec = {"source": e["path"], "status": "unpacked", "extracted_files": extracted_list}
        except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
            rec = {"source": e["path"], "status": "failed", "error": str(exc), "extracted_files": extracted_list}
        results.append(rec)
        ledger_events.append({
            "ts": iso_now(), "stage": "unpack", "action": "unpack_archive",
            "source": e["path"], "count": len(extracted_list), "status": rec["status"],
        })
    return results


def make_archive(out_dir, organized_files, ledger_events):
    out_dir = Path(out_dir)
    zpath = out_dir / "archive.zip"
    # Deduplicate by path defensively (should already be unique after plan_layout fix)
    unique_files = {}
    for e in sorted(organized_files, key=lambda x: x["path"]):
        unique_files.setdefault(e["path"], e)
    ordered = [unique_files[k] for k in sorted(unique_files.keys())]

    manifest = {
        "created_utc": iso_now(),
        "files": [{"path": e["path"], "size": e["size"], "sha256": e["sha256"]} for e in ordered],
    }
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for e in ordered:
            zf.write(out_dir / "organized" / e["path"], arcname=e["path"])
        zf.writestr("MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    problems = []
    with zipfile.ZipFile(zpath, "r") as zf:
        names = [i.filename for i in zf.infolist()]
        name_set = set(names)
        if len(names) != len(name_set):
            problems.append({"path": "archive.zip", "code": "duplicate_zip_entries"})
        for e in manifest["files"]:
            if e["path"] not in name_set:
                problems.append({"path": e["path"], "code": "missing_in_zip"})
                continue
            with zf.open(e["path"], "r") as member_stream:
                h = sha256_stream(member_stream)
            if h != e["sha256"]:
                problems.append({"path": e["path"], "code": "hash_mismatch"})
        if "MANIFEST.json" not in name_set:
            problems.append({"path": "MANIFEST.json", "code": "manifest_missing"})

    arch_sha = sha256_file(zpath)
    ledger_events.append({
        "ts": iso_now(), "stage": "archive", "action": "build_and_verify_zip",
        "target": "archive.zip", "sha256": arch_sha, "file_count": len(ordered),
        "verified": not problems, "status": "done" if not problems else "verify_failed",
    })
    return {
        "path": "archive.zip",
        "size": zpath.stat().st_size,
        "sha256": arch_sha,
        "file_count": len(manifest["files"]),
        "verified": not problems,
        "problems": problems,
        "manifest": "MANIFEST.json",
    }


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def write_metadata_csv(path, files, ops_by_source):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = [
        "source_path", "target_path", "operation_status", "file_type", "ext",
        "size", "sha256", "mtime", "permissions", "encoding",
        "project", "year", "title", "author", "doi", "instrument",
        "version", "retention_policy", "access_scope", "duplicate_of", "provenance_summary",
    ]
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(cols)
        for e in files:
            meta = e["metadata"]
            op = ops_by_source.get(e["path"], {})
            prov = "; ".join(f"{k}={v}" for k, v in sorted(e["metadata_sources"].items()))
            row = [
                e["path"],
                op.get("target", ""),
                op.get("status", ""),
                e["file_type"],
                e["ext"],
                e["size"],
                e["sha256"],
                e["mtime"],
                e["permissions"],
                e["encoding"],
                meta.get("project", ""),
                meta.get("year", ""),
                meta.get("title", ""),
                meta.get("author", ""),
                meta.get("doi", ""),
                meta.get("instrument", ""),
                meta.get("version", ""),
                meta.get("retention_policy", ""),
                meta.get("access_scope", ""),
                op.get("duplicate_of") or "",
                prov,
            ]
            # Clean embedded newlines so every CSV line is single-line parseable
            writer.writerow([str(v).replace("\r", " ").replace("\n", " ") if v is not None else "" for v in row])


def build_search_index(case_id, files, ops, dupe_groups, chains, link_audit, alias_records, bib_records):
    ops_by_src = {op["source"]: op for op in ops}
    latest_by_base = {}
    base_counts = {}
    for ch in chains:
        base_counts[ch["base"]] = base_counts.get(ch["base"], 0) + 1
    for ch in chains:
        ext_sfx = Path(ch["latest_path"]).suffix
        key = ch["base"] if base_counts[ch["base"]] == 1 else f"{ch['project']}/{ch['base']}{ext_sfx}"
        if key in latest_by_base:
            key = f"{ch['project']}/{ch['base']}{ext_sfx}__{len(latest_by_base) + 1}"
        latest_by_base[key] = {
            "base": ch["base"],
            "latest_path": ch["latest_path"],
            "project": ch["project"],
            "versions": [v["path"] for v in ch["versions"]],
        }
    indexed_files = []
    for e in files:
        op = ops_by_src.get(e["path"], {})
        indexed_files.append({
            "path": e["path"],
            "target": op.get("target"),
            "status": op.get("status"),
            "sha256": e["sha256"],
            "size": e["size"],
            "mtime": e["mtime"],
            "file_type": e["file_type"],
            "ext": e["ext"],
            "duplicate_of": op.get("duplicate_of"),
            "metadata": e["metadata"],
            "metadata_sources": e["metadata_sources"],
        })
    return {
        "case_id": case_id,
        "generated_utc": iso_now(),
        "files": indexed_files,
        "bib_records": bib_records,
        "aliases": alias_records,
        "latest_by_base": latest_by_base,
        "duplicates": [{"sha256": h, "paths": [x["path"] for x in items]} for h, items in sorted(dupe_groups.items())],
        "broken_links": link_audit["broken_links"],
    }


def execute_query(index_obj, query_spec):
    """Answer a structured query against index.json using grounded file/record evidence."""
    qtype = (query_spec.get("type") or "search").lower()
    qid = query_spec.get("id") or "query"
    files = index_obj.get("files", [])

    if qtype == "latest_version":
        target = str(query_spec.get("target") or query_spec.get("base") or "").casefold().strip()
        matches = []
        for key, info in index_obj.get("latest_by_base", {}).items():
            base_val = str(info.get("base") or key).casefold()
            if target in base_val or target in key.casefold() or any(target in p.casefold() for p in info["versions"]):
                matches.append({"base": info.get("base") or key, **info})
        return {"id": qid, "type": qtype, "query": query_spec, "matches": matches, "found": bool(matches)}

    if qtype == "duplicates":
        return {
            "id": qid, "type": qtype, "query": query_spec,
            "matches": index_obj.get("duplicates", []), "found": bool(index_obj.get("duplicates")),
        }

    if qtype == "broken_links":
        return {
            "id": qid, "type": qtype, "query": query_spec,
            "matches": index_obj.get("broken_links", []), "found": bool(index_obj.get("broken_links")),
        }

    if qtype == "alias":
        target = str(query_spec.get("target") or query_spec.get("alias") or "").casefold().strip()
        matches = [a for a in index_obj.get("aliases", [])
                   if target in a["alias"].casefold() or target in a["target"].casefold()]
        return {"id": qid, "type": qtype, "query": query_spec, "matches": matches, "found": bool(matches)}

    # General multi-field search
    kw = str(query_spec.get("keyword") or query_spec.get("q") or "").casefold().strip()
    author_f = str(query_spec.get("author") or "").casefold().strip()
    year_f = str(query_spec.get("year") or "").strip()
    doi_f = str(query_spec.get("doi") or "").casefold().strip()
    proj_f = str(query_spec.get("project") or "").casefold().strip()
    type_f = str(query_spec.get("file_type") or query_spec.get("type_filter") or "").casefold().strip()
    sha_f = str(query_spec.get("sha256") or "").casefold().strip()

    hits = []
    for f in files:
        meta = f.get("metadata") or {}
        if author_f and author_f not in str(meta.get("author") or "").casefold():
            continue
        if year_f and year_f != str(meta.get("year") or ""):
            continue
        if doi_f and doi_f not in str(meta.get("doi") or "").casefold():
            continue
        if proj_f and proj_f not in str(meta.get("project") or "").casefold():
            continue
        if type_f and type_f != str(f.get("file_type") or "").casefold():
            continue
        if sha_f and not str(f.get("sha256") or "").casefold().startswith(sha_f):
            continue
        if kw:
            hay = " ".join([
                str(f.get("path", "")), str(f.get("target", "")),
                str(meta.get("title", "")), str(meta.get("author", "")),
                str(meta.get("project", "")), str(meta.get("doi", "")),
                str(meta.get("instrument", "")), str(meta.get("notes", "")),
                " ".join(meta.get("tags", [])) if isinstance(meta.get("tags"), list) else str(meta.get("tags", "")),
            ]).casefold()
            if kw not in hay:
                continue
        hits.append({"path": f["path"], "target": f.get("target"), "sha256": f["sha256"], "metadata": meta})

    bib_hits = []
    for r in index_obj.get("bib_records", []):
        if author_f and author_f not in str(r.get("author") or "").casefold():
            continue
        if year_f and year_f != str(r.get("year") or ""):
            continue
        if doi_f and doi_f not in str(r.get("doi") or "").casefold():
            continue
        if kw:
            hay = " ".join(str(r.get(k) or "") for k in ("title", "author", "doi", "journal", "citekey")).casefold()
            if kw not in hay:
                continue
        if any([kw, author_f, year_f, doi_f]):
            bib_hits.append(r)

    return {
        "id": qid, "type": "search", "query": query_spec,
        "matches": hits, "bib_matches": bib_hits, "found": bool(hits or bib_hits),
    }


def build_recovery_plan(errors, skipped, ops, diagnostics, link_audit, version_anomalies, archive):
    actions = []
    for err in errors:
        code = err.get("code", "error")
        action = "Inspect error and re-run."
        if code == "input_missing":
            action = "Verify configured root path in case.json or mount missing directory, then re-run."
        elif code == "permission_denied_dir":
            action = "Grant read/execute permissions on directory and re-run incrementally."
        elif code == "unreadable":
            action = "Restore read permissions or replace unreadable source file, then re-run."
        actions.append({"priority": "high", "code": code, "path": err.get("path"), "detail": err.get("message"), "recovery": action})

    for op in ops:
        st = op.get("status")
        if st in ("failed", "verify_failed", "conflict_unresolved"):
            actions.append({
                "priority": "high",
                "code": f"operation_{st}",
                "path": op.get("source"),
                "target": op.get("target"),
                "detail": op.get("error", st),
                "recovery": "Resolve target conflict or disk error and re-run filelib.py run (idempotent).",
            })
        elif st == "conflict_renamed":
            actions.append({
                "priority": "medium",
                "code": "conflict_renamed",
                "path": op.get("source"),
                "target": op.get("target"),
                "detail": f"collided with {op.get('conflict_with')}; preserved via content-hash suffix",
                "recovery": "Review both files and record an admin version note if one supersedes the other.",
            })

    if archive and archive.get("verified") is False:
        actions.append({
            "priority": "high",
            "code": "archive_verification_failed",
            "path": archive.get("path"),
            "detail": f"{len(archive.get('problems', []))} archive verification problem(s)",
            "recovery": "Check disk space and re-run archive generation.",
        })

    for s in skipped:
        if s["reason"] in ("symlink", "symlink_dir", "broken_symlink", "broken_symlink_dir"):
            actions.append({
                "priority": "medium" if "broken" in s["reason"] else "low",
                "code": s["status"],
                "path": s["path"],
                "detail": f"target={s.get('link_target', 'unknown')}",
                "recovery": "Verify whether symlink target belongs in handoff; copy target explicitly if needed.",
            })

    for d in diagnostics:
        actions.append({
            "priority": "medium",
            "code": d.get("code", "diagnostic"),
            "path": d.get("path"),
            "detail": d.get("message"),
            "recovery": "Fix malformed record or corrupted container at cited location and re-run.",
        })

    for bl in link_audit["broken_links"]:
        sugg = bl.get("recovery_suggestions") or []
        rec_msg = f"Candidate target(s): {', '.join(sugg)}" if sugg else "Locate missing file or update broken reference."
        actions.append({
            "priority": "medium",
            "code": "broken_link",
            "path": bl["source_file"],
            "line": bl.get("line"),
            "detail": f"unresolved {bl['kind']} -> {bl['raw_target']}",
            "recovery": rec_msg,
        })

    for an in version_anomalies:
        actions.append({
            "priority": "medium",
            "code": an["code"],
            "path": an.get("newer_version") or (an.get("paths")[0] if an.get("paths") else None),
            "detail": an["message"],
            "recovery": "Confirm latest authoritative version via content diff and document in VERSION_NOTES.md.",
        })

    return {"total_actions": len(actions), "actions": actions}


def write_handoff_report(path, case_id, status, status_reason, counts, dupe_groups, chains, link_audit, recovery_plan, archive):
    lines = [
        f"# Research File Library Handoff Report ({case_id})",
        "",
        f"- **Status**: `{status}` ({status_reason})",
        f"- **Scanned Regular Files**: {counts['scanned_files']} ({counts['scanned_bytes']} bytes)",
        f"- **Exact Duplicate Groups (SHA-256)**: {counts['duplicate_groups']}",
        f"- **Reconstructed Version Chains**: {counts['version_chains']}",
        f"- **Operations Completed / Failed / Skipped**: {counts['operations_done']} / {counts['operations_failed']} / {counts['skipped']}",
        f"- **Broken Links / Orphans**: {counts['broken_links']} / {counts['orphan_files']}",
        f"- **Archive Verified**: `{archive.get('verified') if isinstance(archive, dict) else 'not_requested'}`",
        "",
        "## Version Chains (Latest Authoritative Files)",
    ]
    if chains:
        for ch in chains:
            inv_note = f" [WARNING: {len(ch['mtime_inversions'])} mtime inversion(s)]" if ch["mtime_inversions"] else ""
            lines.append(f"- `{ch['project']}/{ch['base']}` → latest: `{ch['latest_path']}` ({len(ch['versions'])} versions, evidence: {', '.join(ch['evidence_sources'])}){inv_note}")
    else:
        lines.append("- None detected.")

    lines.extend(["", "## Exact Duplicate Groups (By SHA-256)"])
    if dupe_groups:
        for h, items in sorted(dupe_groups.items()):
            lines.append(f"- `{h[:12]}...`: " + ", ".join(f"`{x['path']}`" for x in items))
    else:
        lines.append("- None detected.")

    lines.extend(["", "## Recovery & Audit Actions"])
    if recovery_plan["actions"]:
        for act in recovery_plan["actions"][:30]:
            lines.append(f"- **[{act['priority'].upper()}] `{act['code']}`** (`{act.get('path')}`): {act['detail']} — *Recovery*: {act['recovery']}")
    else:
        lines.append("- No recovery actions required.")

    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def contract_field_spec(contract):
    """Return (all_names, required_names) declared by case.output_contract.

    Handles JSON Schema (required + properties, nested schema), {fields: [...]},
    {required_fields: [...], optional_fields: [...]}, lists of strings/dicts,
    and flat dicts. When required_fields/required is explicitly present, only
    those fields are marked strictly required; otherwise all listed fields are
    required.
    """
    all_names, req_names = [], []
    explicit_req = False

    def _from_list(lst):
        out = []
        for item in lst:
            if isinstance(item, str) and item:
                out.append(item)
            elif isinstance(item, dict):
                for k in ("name", "field", "key", "id"):
                    if isinstance(item.get(k), str) and item[k]:
                        out.append(item[k])
                        break
        return out

    if isinstance(contract, dict):
        if isinstance(contract.get("schema"), (dict, list)):
            return contract_field_spec(contract["schema"])
        if isinstance(contract.get("fields"), (dict, list)):
            return contract_field_spec(contract["fields"])
        if isinstance(contract.get("required_fields"), list):
            explicit_req = True
            r = _from_list(contract["required_fields"])
            req_names.extend(r)
            all_names.extend(r)
        if isinstance(contract.get("optional_fields"), list):
            all_names.extend(_from_list(contract["optional_fields"]))
        if isinstance(contract.get("required"), list):
            explicit_req = True
            r = _from_list(contract["required"])
            req_names.extend(r)
            all_names.extend(r)
        if isinstance(contract.get("properties"), dict):
            all_names.extend(str(k) for k in contract["properties"].keys())
        if not all_names:
            meta_keys = {"type", "title", "description", "format", "additionalProperties", "$schema", "file", "path"}
            for key in contract:
                if str(key) not in meta_keys:
                    all_names.append(str(key))
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str) and item:
                all_names.append(item)
                req_names.append(item)
            elif isinstance(item, dict):
                fname = None
                for k in ("name", "field", "key", "id"):
                    if isinstance(item.get(k), str) and item[k]:
                        fname = item[k]
                        break
                if fname:
                    all_names.append(fname)
                    if item.get("required", True) is not False:
                        req_names.append(fname)
                    else:
                        explicit_req = True
    elif isinstance(contract, str) and contract:
        all_names = [contract]

    dedup_all = list(dict.fromkeys(all_names))
    if explicit_req:
        dedup_req = list(dict.fromkeys(req_names))
    else:
        dedup_req = list(dedup_all)
    return dedup_all, dedup_req


def contract_field_names(contract):
    """Return the field names declared by case.output_contract."""
    return contract_field_spec(contract)[0]


def _resolve_dotted_path(root_obj, dotted):
    cur = root_obj
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def apply_output_contract(result, contract, bindings):
    """Add every output_contract field at top level; unbound required fields become null + partial."""
    names, req_names = contract_field_spec(contract)
    req_set = set(req_names)
    unbound_required = []
    unbound_optional = []
    for name in names:
        if name in result:
            continue
        if name in bindings:
            result[name] = bindings[name]
            continue
        if "." in name:
            found, val = _resolve_dotted_path(result, name)
            if not found:
                found, val = _resolve_dotted_path(bindings, name)
            if found:
                result[name] = val
                continue
        result[name] = None
        if name in req_set:
            unbound_required.append(name)
        else:
            unbound_optional.append(name)
    for name in unbound_required:
        result["uncertainties"].append({
            "kind": "output_contract_field_unbound",
            "field": name,
            "required": True,
            "note": "required field in output_contract has no deterministic binding; left null instead of fabricating",
        })
    for name in unbound_optional:
        result["uncertainties"].append({
            "kind": "output_contract_field_unbound",
            "field": name,
            "required": False,
            "note": "optional field in output_contract has no deterministic binding; left null instead of fabricating",
        })
    if unbound_required:
        if result["status"] == "answered":
            result["status"] = "partial"
        note = "some required output_contract fields unbound: " + ", ".join(unbound_required)
        if note not in result["status_reason"]:
            result["status_reason"] = (result["status_reason"] + "; " + note).strip("; ")
    return result


def resolve_root(case, case_path, cli_root=None):
    """Resolve input root with strict explicit-path semantics and smart Harbor fallback."""
    meta_excludes = {case_path.name, "task.md", "challenge.json", "config.json"}
    if cli_root:
        p = Path(cli_root)
        p = p if p.is_absolute() else (Path.cwd() / p).resolve()
        ex = meta_excludes if p.resolve() == case_path.parent.resolve() else set()
        return p, "cli_override", ex

    # Check explicit root keys at top-level or nested inputs/paths dicts
    search_dicts = [case]
    for subk in ("inputs", "input", "paths", "config"):
        if isinstance(case.get(subk), dict):
            search_dicts.append(case[subk])
    for d in search_dicts:
        for key in EXPLICIT_ROOT_KEYS:
            val = d.get(key)
            if isinstance(val, str) and val.strip():
                p = Path(val.strip())
                if not p.is_absolute():
                    p = (case_path.parent / p).resolve()
                ex = meta_excludes if p.resolve() == case_path.parent.resolve() else set()
                return p, f"explicit:{key}", ex

    # No explicit root key: check conventional subdirectories under case_path.parent, then /input/
    for sub in CONVENTIONAL_SUBDIRS:
        cand = case_path.parent / sub
        if cand.is_dir():
            return cand.resolve(), f"auto_discovered:{sub}", set()
    for sub in CONVENTIONAL_SUBDIRS:
        cand = Path("/input") / sub
        if cand.is_dir():
            return cand.resolve(), f"auto_discovered:/input/{sub}", set()

    # If case directory itself contains non-metadata files/subdirs, use case directory excluding case.json/task.md
    siblings = [p for p in case_path.parent.iterdir() if p.name not in meta_excludes]
    if siblings:
        return case_path.parent.resolve(), "auto_discovered:case_dir", meta_excludes

    return (case_path.parent / "files").resolve(), "fallback:default_files", set()


def run_case(case_path, out_dir, work_dir=None, dry_run=False, cli_root=None,
             cli_layout=None, cli_dedupe=None, cli_normalize_names=None,
             cli_unpack_archives=None, cli_archive=None):
    case_path = Path(case_path)
    if not case_path.exists():
        raise SystemExit(f"case not found: {case_path}")
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        raise SystemExit(f"error: cannot parse case JSON {case_path}: {exc}")
    if not isinstance(case, dict):
        raise SystemExit("error: case.json must be a JSON object")

    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    case_id = str(case.get("case_id") or case.get("id") or case_path.stem)
    root, root_resolution, exclude_top = resolve_root(case, case_path, cli_root=cli_root)
    options = case.get("options") or {}
    layout = cli_layout or case.get("layout") or options.get("layout") or "project/year/type"
    dedupe_mode = cli_dedupe or options.get("dedupe") or case.get("dedupe") or "keep_all"
    drop_dupes = dedupe_mode == "drop_duplicates"
    if cli_archive is not None:
        want_archive = bool(cli_archive)
    elif "archive" in options:
        want_archive = bool(options["archive"])
    elif "archive" in case:
        want_archive = bool(case["archive"])
    else:
        want_archive = True
    if cli_unpack_archives is not None:
        want_unpack = bool(cli_unpack_archives)
    else:
        want_unpack = bool(options.get("unpack_archives", case.get("unpack_archives", False)))
    if cli_normalize_names is not None:
        normalize_names = bool(cli_normalize_names)
    else:
        normalize_names = bool(options.get("normalize_names", case.get("normalize_names", False)))

    ledger_events = [{
        "ts": iso_now(), "stage": "init", "action": "start_run",
        "case_id": case_id, "root": str(root).replace("\\", "/"),
        "root_resolution": root_resolution, "dry_run": dry_run, "layout": layout,
    }]

    files, skipped, errors, empty_dirs, extracted = scan(root, exclude_top_names=exclude_top, extract_content=True)
    ledger_events.append({
        "ts": iso_now(), "stage": "scan", "action": "inventory_complete",
        "files": len(files), "skipped": len(skipped), "errors": len(errors), "empty_dirs": len(empty_dirs),
    })

    alias_map, alias_records = reconcile_metadata(files, extracted, case)
    dupe_groups = group_duplicates(files)
    near_dupes = find_metadata_duplicates(files, extracted["bib_records"])
    chains, version_anomalies = build_versions(files, extracted, alias_map)
    link_audit = audit_links_and_orphans(files, skipped, extracted, alias_map, empty_dirs=empty_dirs)
    ops = plan_layout(files, layout, dupe_groups, drop_dupes, normalize_names=normalize_names)

    unpacked = []
    if dry_run:
        for op in ops:
            if op["status"] in ("planned", "conflict_renamed", "duplicate_renamed"):
                op["planned_status"] = op["status"]
                op["status"] = "not_run"
        ledger_events.append({"ts": iso_now(), "stage": "organize", "action": "dry_run_skip", "planned_ops": len(ops)})
    else:
        ops = apply_ops(ops, root, out_dir, ledger_events)
        if want_unpack:
            unpacked = unpack_safe_archives(files, out_dir, ledger_events)

    applied_statuses = ("done", "already_present", "conflict_renamed", "duplicate_renamed")
    applied = [op for op in ops if op["status"] in applied_statuses]
    organized_files = []
    for op in applied:
        p = out_dir / "organized" / op["target"]
        organized_files.append({
            "path": op["target"],
            "source": op["source"],
            "size": p.stat().st_size if p.exists() else 0,
            "sha256": op["sha256"],
        })

    archive = None
    if want_archive and not dry_run:
        if organized_files:
            archive = make_archive(out_dir, organized_files, ledger_events)
        else:
            archive = {"path": "archive.zip", "status": "not_created", "reason": "no organized files"}

    # Strip internal fields before persisting JSON
    clean_files = []
    for e in files:
        c = {k: v for k, v in e.items() if not k.startswith("_")}
        clean_files.append(c)

    ops_by_source = {op["source"]: op for op in ops}

    counts = {
        "scanned_files": len(clean_files),
        "scanned_bytes": sum(e["size"] for e in clean_files),
        "duplicate_groups": len(dupe_groups),
        "near_duplicate_groups": len(near_dupes),
        "version_chains": len(chains),
        "bib_records": len(extracted["bib_records"]),
        "operations_total": len(ops),
        "operations_done": len(applied),
        "operations_failed": sum(1 for op in ops if op["status"] in ("failed", "verify_failed", "conflict_unresolved")),
        "skipped": len(skipped),
        "empty_dirs": len(empty_dirs),
        "broken_links": link_audit["broken_count"],
        "orphan_files": link_audit["orphan_count"],
        "diagnostics": len(extracted["diagnostics"]),
    }

    manifest = {
        "case_id": case_id,
        "generated_utc": iso_now(),
        "root": str(root).replace("\\", "/"),
        "root_resolution": root_resolution,
        "layout": layout,
        "counts": {"scanned": len(clean_files), "bytes": counts["scanned_bytes"]},
        "files": clean_files,
        "bib_records": extracted["bib_records"],
        "aliases": alias_records,
        "empty_dirs": empty_dirs,
        "skipped": skipped,
        "diagnostics": extracted["diagnostics"],
        "errors": errors,
    }
    recovery_plan = build_recovery_plan(errors, skipped, ops, extracted["diagnostics"], link_audit, version_anomalies, archive)
    search_index = build_search_index(case_id, clean_files, ops, dupe_groups, chains, link_audit, alias_records, extracted["bib_records"])

    # Execute any case-specified queries / searches
    raw_queries = case.get("queries") or case.get("searches") or case.get("questions") or []
    query_answers = []
    if isinstance(raw_queries, list):
        for idx, q in enumerate(raw_queries, 1):
            if isinstance(q, str):
                qspec = {"id": f"q{idx}", "type": "search", "keyword": q}
            elif isinstance(q, dict):
                qspec = dict(q)
                qspec.setdefault("id", f"q{idx}")
            else:
                continue
            query_answers.append(execute_query(search_index, qspec))

    # Determine honest overall status
    status = "answered"
    reasons = []
    if errors and any(err["code"] == "input_missing" for err in errors):
        status = "input_error"
        reasons.append("input root missing")
    elif errors:
        status = "partial"
        reasons.append(f"{len(errors)} file/directory error(s)")
    if counts["operations_failed"]:
        status = "partial" if status == "answered" else status
        reasons.append(f"{counts['operations_failed']} operation(s) failed")
    if want_archive and archive and archive.get("verified") is False:
        status = "partial" if status == "answered" else status
        reasons.append("archive verification failed")
    if want_unpack and any(u["status"] != "unpacked" for u in unpacked):
        status = "partial" if status == "answered" else status
        reasons.append("one or more archives refused or failed to unpack")
    if skipped and status == "answered":
        reasons.append(f"{len(skipped)} symlink/unreadable entry(ies) skipped")
    if not clean_files and status == "answered":
        reasons.append("input root contains no regular files")

    status_reason = "; ".join(reasons) if reasons else "completed"

    rollback_manifest = {
        "policy": "copy_only_source_untouched",
        "source_modified": False,
        "dry_run": dry_run,
        "created_organized_files": [
            {"target": "organized/" + e["path"], "source": e["source"], "sha256": e["sha256"]}
            for e in organized_files
        ],
        "created_archive": archive["path"] if (isinstance(archive, dict) and archive.get("verified") is True) else None,
        "reversibility_note": "Source files under input root were never moved or altered; remove organized/ and archive.zip to cleanly revert output artifacts.",
    }

    # Write all artifacts
    write_json(out_dir / "manifest.json", manifest)
    write_json(out_dir / "operations.json", {"case_id": case_id, "operations": ops, "unpacked_archives": unpacked, "rollback_manifest": rollback_manifest})
    write_json(out_dir / "version_chains.json", {"case_id": case_id, "chains": chains, "anomalies": version_anomalies})
    write_json(out_dir / "broken_links.json", {"case_id": case_id, **link_audit, "aliases": alias_records})
    write_json(out_dir / "recovery_plan.json", {"case_id": case_id, **recovery_plan})
    write_json(out_dir / "index.json", search_index)
    write_jsonl(out_dir / "provenance_ledger.jsonl", ledger_events)
    write_metadata_csv(out_dir / "metadata_catalog.csv", clean_files, ops_by_source)
    write_handoff_report(
        out_dir / "HANDOFF_REPORT.md", case_id, status, status_reason, counts,
        dupe_groups, chains, link_audit, recovery_plan, archive,
    )

    # Assemble uncertainties & risk flags
    uncertainties = []
    for s in skipped:
        uncertainties.append({"kind": "skipped", "path": s["path"], "reason": s["reason"], "status": s["status"]})
    if not clean_files:
        uncertainties.append({"kind": "empty_input", "note": "no regular files found; nothing was organized"})
    if want_archive and archive and archive.get("status") == "not_created":
        uncertainties.append({"kind": "archive", "note": archive.get("reason", "archive not created")})
    if dry_run:
        uncertainties.append({"kind": "dry_run", "note": "no files copied and no archive created"})
    for d in extracted["diagnostics"]:
        uncertainties.append({"kind": "diagnostic", "code": d.get("code"), "path": d.get("path"), "note": d.get("message")})
    for bl in link_audit["broken_links"]:
        uncertainties.append({"kind": "broken_link", "path": bl["source_file"], "target": bl["raw_target"], "note": bl["reason"]})
    for an in version_anomalies:
        uncertainties.append({"kind": an["code"], "note": an["message"]})
    for c in chains:
        for d in c.get("diffs", []):
            if d.get("text_diff", {}).get("error"):
                uncertainties.append({"kind": "diff", "from": d["from"], "to": d["to"], "note": d["text_diff"]["error"]})

    risk_flags = []
    for s in skipped:
        risk_flags.append({"code": "skipped_" + str(s.get("reason")), "path": s.get("path")})
    for op in ops:
        if op.get("status") in ("failed", "verify_failed", "conflict_unresolved", "conflict_renamed"):
            risk_flags.append({"code": "operation_" + op["status"], "path": op.get("target")})
    for err in errors:
        risk_flags.append({"code": err.get("code", "input_error"), "path": err.get("path")})
    for d in extracted["diagnostics"]:
        risk_flags.append({"code": d.get("code", "diagnostic"), "path": d.get("path")})
    for bl in link_audit["broken_links"]:
        risk_flags.append({"code": "broken_link", "path": bl["source_file"], "target": bl["raw_target"]})
    for an in version_anomalies:
        risk_flags.append({"code": an["code"], "path": an.get("newer_version")})
    if archive and archive.get("verified") is False:
        risk_flags.append({"code": "archive_verification_failed"})
    if not clean_files:
        risk_flags.append({"code": "empty_input"})
    if dry_run:
        risk_flags.append({"code": "dry_run_no_changes"})

    claims = [
        {"id": "c1", "text": f"scanned {len(clean_files)} regular file(s), {counts['scanned_bytes']} bytes, under {str(root).replace(os.sep, '/')}",
         "evidence": "manifest.json#files", "location": "manifest.json"},
        {"id": "c2", "text": f"identified {len(dupe_groups)} exact duplicate group(s) by SHA-256 and {len(near_dupes)} metadata near-duplicate group(s)",
         "evidence": "manifest.json#files[].sha256", "location": "manifest.json"},
        {"id": "c3", "text": f"reconstructed {len(chains)} version chain(s) with {len(version_anomalies)} anomaly flag(s)",
         "evidence": "version_chains.json", "location": "version_chains.json"},
        {"id": "c4", "text": f"audited {link_audit['resolved_count'] + link_audit['broken_count']} link(s): {link_audit['resolved_count']} resolved, {link_audit['broken_count']} broken, {link_audit['orphan_count']} orphan(s)",
         "evidence": "broken_links.json", "location": "broken_links.json"},
    ]
    if archive and archive.get("verified") is True:
        claims.append({"id": "c5", "text": f"archive.zip round-trip SHA-256 verified for {archive['file_count']} file(s)",
                       "evidence": archive["path"], "location": "archive.zip"})

    artifact_paths = [
        "manifest.json", "operations.json", "version_chains.json", "broken_links.json",
        "recovery_plan.json", "index.json", "provenance_ledger.jsonl",
        "metadata_catalog.csv", "HANDOFF_REPORT.md",
    ]
    if archive and archive.get("verified") is True:
        artifact_paths.append("archive.zip")

    result = {
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "generated_utc": iso_now(),
        "result": {
            "counts": counts,
            "manifest": "manifest.json",
            "operations": "operations.json",
            "version_chains": "version_chains.json",
            "broken_links_report": "broken_links.json",
            "recovery_plan": "recovery_plan.json",
            "index": "index.json",
            "provenance_ledger": "provenance_ledger.jsonl",
            "metadata_catalog": "metadata_catalog.csv",
            "handoff_report": "HANDOFF_REPORT.md",
            "duplicates": [{"sha256": h, "paths": [e["path"] for e in items]} for h, items in sorted(dupe_groups.items())],
            "near_duplicates": near_dupes,
            "chains": chains,
            "broken_links": link_audit["broken_links"],
            "orphan_files": link_audit["orphan_files"],
            "aliases": alias_records,
            "empty_dirs": empty_dirs,
            "archive": archive,
            "unpacked_archives": unpacked,
            "layout": layout,
            "outputs": [e["path"] for e in organized_files],
            "query_answers": query_answers,
        },
        "claims": claims,
        "uncertainties": uncertainties,
        "sources": [
            {"kind": "case", "path": str(case_path).replace("\\", "/")},
            {"kind": "input_root", "path": str(root).replace("\\", "/"), "resolution": root_resolution},
            {"kind": "artifacts", "paths": artifact_paths},
        ],
        "errors": errors,
    }

    collection_summary = {
        "counts": counts,
        "duplicate_groups": len(dupe_groups),
        "version_chains": len(chains),
        "broken_links": link_audit["broken_count"],
        "orphan_files": link_audit["orphan_count"],
        "archive": archive,
        "layout": layout,
        "organized_files": [e["path"] for e in organized_files],
        "uncertainties": len(uncertainties),
    }
    bindings = {
        "collection_summary": collection_summary,
        "summary": collection_summary,
        "risk_flags": risk_flags,
        "counts": counts,
        "files": clean_files,
        "file_list": clean_files,
        "inventory": clean_files,
        "metadata": clean_files,
        "metadata_manifest": clean_files,
        "manifest_files": clean_files,
        "bib_records": extracted["bib_records"],
        "bibliography": extracted["bib_records"],
        "duplicates": result["result"]["duplicates"],
        "duplicate_groups": result["result"]["duplicates"],
        "near_duplicates": near_dupes,
        "versions": chains,
        "version_chains": chains,
        "version_relations": chains,
        "aliases": alias_records,
        "broken_links": link_audit["broken_links"],
        "orphan_files": link_audit["orphan_files"],
        "orphans": link_audit["orphan_files"],
        "empty_dirs": empty_dirs,
        "operations": ops,
        "operation_log": ops,
        "logs": ops,
        "provenance": ledger_events,
        "provenance_ledger": ledger_events,
        "archive": archive,
        "layout": layout,
        "outputs": result["result"]["outputs"],
        "organized_files": result["result"]["outputs"],
        "skipped": skipped,
        "skipped_files": skipped,
        "artifacts": artifact_paths,
        "changes": ops,
        "change_log": ops,
        "directories": sorted({os.path.dirname(p).replace("\\", "/") or "." for p in result["result"]["outputs"]}),
        "directory_tree": {
            "layout": layout,
            "directories": sorted({os.path.dirname(p).replace("\\", "/") or "." for p in result["result"]["outputs"]}),
            "outputs": result["result"]["outputs"],
        },
        "recovery": recovery_plan,
        "recovery_plan": recovery_plan,
        "repair_plan": recovery_plan,
        "rollback": rollback_manifest,
        "rollback_plan": rollback_manifest,
        "rollback_manifest": rollback_manifest,
        "queries": query_answers,
        "query_answers": query_answers,
        "search_results": query_answers,
        "answers": query_answers,
        "index": search_index,
        "file_manifest": clean_files,
        "metadata_table": "metadata_catalog.csv",
        "version_graph": chains,
        "duplicate_files": result["result"]["duplicates"],
        "broken_references": link_audit["broken_links"],
        "audit_log": ledger_events,
        "archive_manifest": archive,
        "handover_report": "HANDOFF_REPORT.md",
        "handoff_report": "HANDOFF_REPORT.md",
        "unpacked_files": unpacked,
        "diagnostics": extracted["diagnostics"],
        "file_tree": {
            "layout": layout,
            "directories": sorted({os.path.dirname(p).replace("\\", "/") or "." for p in result["result"]["outputs"]}),
            "outputs": result["result"]["outputs"],
        },
        "field_dictionary": [
            "path", "file_type", "mime", "size", "sha256", "mtime", "permissions",
            "encoding", "project", "year", "title", "author", "doi", "instrument",
            "version", "retention_policy", "access_scope", "source_origin",
        ],
    }
    for k, v in result["result"].items():
        bindings.setdefault(k, v)
    apply_output_contract(result, case.get("output_contract"), bindings)
    write_json(out_dir / "result.json", result)
    return result


def verify_output_dir(out_dir):
    """Independently re-hash organized files and archive.zip members against manifest/operations."""
    out_dir = Path(out_dir)
    problems = []
    ops_path = out_dir / "operations.json"
    if not ops_path.is_file():
        return {"verified": False, "checked_files": 0, "checked_archive_members": 0, "problems": ["operations.json missing"]}
    ops = json.loads(ops_path.read_text(encoding="utf-8")).get("operations", [])
    checked_files = 0
    for op in ops:
        if op.get("status") in ("done", "already_present", "conflict_renamed", "duplicate_renamed"):
            tgt = out_dir / "organized" / op["target"]
            if not tgt.is_file():
                problems.append(f"missing organized file: {op['target']}")
                continue
            actual = sha256_file(tgt)
            if actual != op["sha256"]:
                problems.append(f"hash mismatch on disk for {op['target']}: expected {op['sha256']}, got {actual}")
            checked_files += 1

    checked_zip = 0
    zpath = out_dir / "archive.zip"
    if zpath.is_file():
        with zipfile.ZipFile(zpath, "r") as zf:
            names = [i.filename for i in zf.infolist()]
            if len(names) != len(set(names)):
                problems.append("duplicate member entries in archive.zip")
            if "MANIFEST.json" not in names:
                problems.append("MANIFEST.json missing inside archive.zip")
            else:
                zmani = json.loads(zf.read("MANIFEST.json").decode("utf-8"))
                for item in zmani.get("files", []):
                    if item["path"] not in names:
                        problems.append(f"archive member missing: {item['path']}")
                        continue
                    with zf.open(item["path"], "r") as ms:
                        h = sha256_stream(ms)
                    if h != item["sha256"]:
                        problems.append(f"archive member hash mismatch: {item['path']}")
                    checked_zip += 1
    return {
        "verified": not problems,
        "checked_files": checked_files,
        "checked_archive_members": checked_zip,
        "problems": problems,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="science file-library organizer, indexer & auditor")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="run full ingestion, versioning, audit, organization, and archiving pipeline")
    p_run.add_argument("--case", required=True)
    p_run.add_argument("--out", required=True)
    p_run.add_argument("--root", help="optional input root override")
    p_run.add_argument("--layout", help="optional layout template override (e.g. project/year/type)")
    p_run.add_argument("--dedupe", choices=["keep_all", "drop_duplicates"], help="optional deduplication policy override")
    p_run.add_argument("--normalize-names", action="store_true", default=None, help="override options.normalize_names=true")
    p_run.add_argument("--unpack-archives", action="store_true", default=None, help="override options.unpack_archives=true")
    p_run.add_argument("--no-archive", action="store_true", help="skip archive.zip generation")
    p_run.add_argument("--workdir")
    p_run.add_argument("--dry-run", action="store_true")

    p_scan = sub.add_parser("scan", help="read-only inventory and content metadata scan")
    p_scan.add_argument("--root", required=True)
    p_scan.add_argument("--out", required=True)

    p_query = sub.add_parser("query", help="query a generated index.json")
    p_query.add_argument("--dir", required=True)
    p_query.add_argument("--type", default="search", choices=["search", "latest_version", "duplicates", "broken_links", "alias"])
    p_query.add_argument("--keyword", default="")
    p_query.add_argument("--target", default="")
    p_query.add_argument("--author", default="")
    p_query.add_argument("--year", default="")
    p_query.add_argument("--doi", default="")
    p_query.add_argument("--project", default="")
    p_query.add_argument("--file-type", default="")
    p_query.add_argument("--sha256", default="")

    p_ver = sub.add_parser("verify", help="independently re-verify organized files and archive.zip SHA-256")
    p_ver.add_argument("--dir", required=True)

    args = ap.parse_args(argv)
    if args.cmd == "scan":
        files, skipped, errors, empty_dirs, extracted = scan(args.root)
        clean_files = [{k: v for k, v in e.items() if not k.startswith("_")} for e in files]
        write_json(args.out, {
            "root": str(args.root).replace("\\", "/"),
            "files": clean_files,
            "bib_records": extracted["bib_records"],
            "empty_dirs": empty_dirs,
            "skipped": skipped,
            "diagnostics": extracted["diagnostics"],
            "errors": errors,
        })
        return 0
    if args.cmd == "query":
        idx_path = Path(args.dir) / "index.json"
        if not idx_path.is_file():
            raise SystemExit(f"index.json not found under {args.dir}")
        idx = json.loads(idx_path.read_text(encoding="utf-8"))
        spec = {
            "id": "cli_query",
            "type": args.type,
            "keyword": args.keyword,
            "target": args.target,
            "author": args.author,
            "year": args.year,
            "doi": args.doi,
            "project": args.project,
            "file_type": args.file_type,
            "sha256": args.sha256,
        }
        print(json.dumps(execute_query(idx, spec), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "verify":
        rep = verify_output_dir(args.dir)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["verified"] else 1

    res = run_case(
        args.case, args.out, args.workdir, args.dry_run,
        cli_root=args.root,
        cli_layout=args.layout,
        cli_dedupe=args.dedupe,
        cli_normalize_names=args.normalize_names,
        cli_unpack_archives=args.unpack_archives,
        cli_archive=(False if args.no_archive else None),
    )
    print(json.dumps({"case_id": res["case_id"], "status": res["status"], "counts": res["result"]["counts"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
