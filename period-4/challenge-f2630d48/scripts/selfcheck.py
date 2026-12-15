#!/usr/bin/env python3
"""selfcheck.py -- validate this Skill package against the platform contract.

Checks, all local and deterministic:

1. Text-resource limits: at most 50 UTF-8 text files, each <= 500 KB,
   total <= 2 MB, and no symbolic links.
2. No binary/forbidden extension (png, pdf, docx, pptx, jpg, ...).
3. Every file is valid UTF-8 text.
4. ``SKILL.md`` exists with valid YAML frontmatter carrying ``name`` and
   ``description``.
5. ``SUBMISSION.md`` exists at the package root and contains the three
   required section headings.
6. ``GITHUB_URL.txt`` exists at the package root.
7. No credentials, tokens or API keys anywhere in the package.
8. No absolute host paths that would only work on the authoring machine.

Exit code is 0 when every check passes, 1 otherwise.

Pure Python 3.9+ standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

VERSION = "1.0.0"

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024

ALLOWED_EXT = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv", ".tex",
    ".py", ".sh", ".bash", ".js", ".mjs", ".cjs", ".html", ".htm", ".css",
    ".svg", ".xml", ".ini", ".cfg", ".rst", ".cfg", "",
}
FORBIDDEN_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".ico",
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".zip", ".gz",
    ".tar", ".7z", ".rar", ".exe", ".dll", ".so", ".dylib", ".bin", ".pyc",
    ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".mov", ".svgz",
}

SECRET_PATTERNS = [
    (r"(?i)\b(api[_-]?key|apikey|secret[_-]?key|access[_-]?token|auth[_-]?token|"
     r"client[_-]?secret|private[_-]?key|passwd|bearer)\b\s*[:=]\s*"
     r"['\"]?[A-Za-z0-9_\-\./+=]{12,}", "credential assignment"),
    (r"\bsk-[A-Za-z0-9]{16,}\b", "OpenAI-style secret key"),
    (r"\bghp_[A-Za-z0-9]{20,}\b", "GitHub personal access token"),
    (r"\bgho_[A-Za-z0-9]{20,}\b", "GitHub OAuth token"),
    (r"\bgithub_pat_[A-Za-z0-9_]{20,}\b", "GitHub fine-grained token"),
    (r"\bAKIA[0-9A-Z]{16}\b", "AWS access key id"),
    (r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b", "Slack token"),
    (r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b",
     "JWT"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "PEM private key"),
]

HOST_PATH_PATTERNS = [
    (r"[A-Za-z]:\\\\?Users\\\\?", "Windows absolute user path"),
    (r"[A-Za-z]:\\\\?GithubProjects", "authoring-machine project path"),
    (r"(?<![\w/])/home/[A-Za-z0-9_.\-]+/", "absolute home path"),
]

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".idea"}


def iter_files(root, skip=()):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in SKIP_DIRS and d not in set(skip)]
        for name in sorted(filenames):
            yield os.path.join(dirpath, name)


def read_frontmatter(path):
    """Minimal YAML frontmatter reader for the two keys we require."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        return None, "cannot read: %s" % exc
    if not text.startswith("---"):
        return None, "file does not start with a '---' YAML frontmatter block"
    end = text.find("\n---", 3)
    if end == -1:
        return None, "frontmatter block is not closed with '---'"
    body = text[3:end]
    data = {}
    for line in body.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_\-]*)\s*:\s*(.*)$", line)
        if m:
            key = m.group(1)
            val = m.group(2).strip().strip("'\"")
            data[key] = val
    return data, None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validate the Skill package.")
    ap.add_argument("root", nargs="?", default=".",
                    help="package root (default: current directory)")
    ap.add_argument("--json", action="store_true", help="emit JSON report")
    ap.add_argument("--skip", action="append", default=[],
                    help="directory name to skip (repeatable)")
    ap.add_argument("--version", action="version", version="selfcheck " + VERSION)
    args = ap.parse_args(argv)

    root = os.path.abspath(args.root)
    errors = []
    warnings = []
    files = []

    if not os.path.isdir(root):
        print("error: not a directory: %s" % root, file=sys.stderr)
        return 2

    # ---- 1/2/3: file inventory, sizes, extensions, encodings, symlinks ----
    total = 0
    for path in iter_files(root, skip=args.skip):
        rel = os.path.relpath(path, root).replace("\\", "/")
        if os.path.islink(path):
            errors.append("symlink not allowed: %s" % rel)
            continue
        try:
            size = os.path.getsize(path)
        except OSError as exc:
            errors.append("cannot stat %s: %s" % (rel, exc))
            continue
        ext = os.path.splitext(path)[1].lower()
        files.append({"path": rel, "bytes": size, "ext": ext})
        total += size

        if size > MAX_FILE_BYTES:
            errors.append("file exceeds 500 KB: %s (%d bytes)" % (rel, size))
        if ext in FORBIDDEN_EXT:
            errors.append("forbidden binary/asset extension '%s': %s" % (ext, rel))
        elif ext not in ALLOWED_EXT:
            warnings.append("unrecognised extension '%s': %s" % (ext, rel))
        if size > 0:
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
                if b"\x00" in data:
                    errors.append("file contains NUL bytes (not text): %s" % rel)
                else:
                    data.decode("utf-8")
            except UnicodeDecodeError:
                errors.append("file is not valid UTF-8: %s" % rel)
            except OSError as exc:
                errors.append("cannot read %s: %s" % (rel, exc))

    if len(files) > MAX_FILES:
        errors.append("too many files: %d (limit %d)" % (len(files), MAX_FILES))
    if total > MAX_TOTAL_BYTES:
        errors.append("total size %d bytes exceeds 2 MB limit" % total)

    # ---- 4: SKILL.md frontmatter ----
    skill_path = os.path.join(root, "SKILL.md")
    if not os.path.isfile(skill_path):
        errors.append("SKILL.md is missing at the package root")
    else:
        fm, err = read_frontmatter(skill_path)
        if err:
            errors.append("SKILL.md frontmatter: %s" % err)
        else:
            for key in ("name", "description"):
                if not fm.get(key):
                    errors.append("SKILL.md frontmatter is missing '%s'" % key)
            if fm.get("name") and not re.match(r"^[a-z0-9][a-z0-9\-]*$", fm["name"]):
                warnings.append(
                    "SKILL.md name '%s' is not lower-kebab-case" % fm["name"])

    # ---- 5: SUBMISSION.md sections ----
    sub_path = os.path.join(root, "SUBMISSION.md")
    if not os.path.isfile(sub_path):
        errors.append("SUBMISSION.md is missing at the package root")
    else:
        with open(sub_path, "r", encoding="utf-8") as fh:
            sub = fh.read()
        for heading in ("\u597d\u4efb\u52a1", "\u597d\u4f5c\u54c1",
                        "\u597d\u6548\u679c"):
            if not re.search(r"^#{1,6}\s*.*" + heading, sub, re.MULTILINE):
                errors.append("SUBMISSION.md has no heading containing '%s'"
                              % heading)

    # ---- 6: GITHUB_URL.txt ----
    url_path = os.path.join(root, "GITHUB_URL.txt")
    if not os.path.isfile(url_path):
        errors.append("GITHUB_URL.txt is missing at the package root")
    else:
        with open(url_path, "r", encoding="utf-8") as fh:
            first = fh.readline().strip()
        if not first:
            errors.append("GITHUB_URL.txt first line is empty")
        elif "PLACEHOLDER" in first.upper():
            warnings.append("GITHUB_URL.txt still holds a PLACEHOLDER; "
                            "the real public URL must be supplied before submission")
        elif not re.match(r"^https?://", first):
            errors.append("GITHUB_URL.txt first line is not an http(s) URL")

    # ---- 7/8: secrets and host paths ----
    for path in iter_files(root, skip=args.skip):
        rel = os.path.relpath(path, root).replace("\\", "/")
        ext = os.path.splitext(path)[1].lower()
        if ext in FORBIDDEN_EXT:
            continue
        try:
            with open(path, "r", encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        for pat, label in SECRET_PATTERNS:
            if re.search(pat, text):
                errors.append("possible %s in %s" % (label, rel))
        for pat, label in HOST_PATH_PATTERNS:
            if re.search(pat, text):
                warnings.append("%s in %s" % (label, rel))

    report = {
        "schema": "g04-selfcheck/v1",
        "checker": "selfcheck.py " + VERSION,
        "root": root,
        "file_count": len(files),
        "file_count_limit": MAX_FILES,
        "total_bytes": total,
        "total_bytes_limit": MAX_TOTAL_BYTES,
        "largest_file": max(files, key=lambda f: f["bytes"]) if files else None,
        "files": files,
        "errors": errors,
        "warnings": warnings,
        "passed": not errors,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("selfcheck %s  root=%s" % (VERSION, root))
        print("files: %d / %d     total: %d bytes (%.1f KB) / 2 MB"
              % (len(files), MAX_FILES, total, total / 1024.0))
        for f in files:
            print("  %8d  %s" % (f["bytes"], f["path"]))
        if warnings:
            print("\nwarnings:")
            for w in warnings:
                print("  ! " + w)
        if errors:
            print("\nerrors:")
            for e in errors:
                print("  x " + e)
        print("\nRESULT: %s" % ("PASS" if not errors else "FAIL"))

    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
