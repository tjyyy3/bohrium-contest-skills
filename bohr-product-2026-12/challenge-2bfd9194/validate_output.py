#!/usr/bin/env python3
"""Validate an output directory produced by scripts/filelib.py or audit the Skill package.

Usage:
  python -B validate_output.py --dir <output_dir> [--case <case.json>] [--compare-official <result.json>] [--no-verify-hashes]
  python -B validate_output.py --check-package <skill_dir>
"""
import argparse
import csv
import hashlib
import json
import math
import os
import re
import sys
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

ALLOWED_PACKAGE_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}

STATUSES = {"answered", "partial", "insufficient_evidence", "input_error"}
OP_STATUSES = {
    "planned", "not_run", "done", "already_present", "duplicate_skipped",
    "duplicate_renamed", "conflict_renamed", "conflict_unresolved",
    "failed", "verify_failed",
}
APPLIED_OP_STATUSES = {"done", "already_present", "conflict_renamed", "duplicate_renamed"}
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]
CHUNK = 1024 * 1024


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


def load_json(path, errors):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"cannot read {path}: {exc}")
        return None


def check_finite(obj, path, errors):
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        errors.append(f"non-finite float at {path}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            check_finite(v, f"{path}.{k}", errors)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            check_finite(v, f"{path}[{i}]", errors)


def contract_field_names(contract):
    names = []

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
            return contract_field_names(contract["schema"])
        if isinstance(contract.get("fields"), (dict, list)):
            return contract_field_names(contract["fields"])
        if isinstance(contract.get("required_fields"), list):
            names.extend(_from_list(contract["required_fields"]))
        if isinstance(contract.get("optional_fields"), list):
            names.extend(_from_list(contract["optional_fields"]))
        if isinstance(contract.get("required"), list):
            names.extend(_from_list(contract["required"]))
        if isinstance(contract.get("properties"), dict):
            names.extend(str(k) for k in contract["properties"].keys())
        if not names:
            meta_keys = {"type", "title", "description", "format", "additionalProperties", "$schema", "file", "path"}
            names.extend(str(k) for k in contract.keys() if str(k) not in meta_keys)
    elif isinstance(contract, list):
        names.extend(_from_list(contract))
    elif isinstance(contract, str) and contract:
        names = [contract]
    return list(dict.fromkeys(names))


def validate(directory, verify_hashes=True, case_path=None):
    d = Path(directory)
    errors, warnings = [], []
    result = load_json(d / "result.json", errors)
    if not isinstance(result, dict):
        errors.append("result.json missing or not an object")
        return {"valid": False, "errors": errors, "warnings": warnings}

    check_finite(result, "result", errors)

    if not isinstance(result.get("case_id"), str) or not result.get("case_id"):
        errors.append("case_id missing")
    if result.get("status") not in STATUSES:
        errors.append(f"invalid status: {result.get('status')!r}")
    if not isinstance(result.get("status_reason"), str):
        errors.append("status_reason missing")

    res = result.get("result")
    if not isinstance(res, dict):
        errors.append("result missing")
        res = {}
    for k in ("counts", "manifest", "operations", "version_chains", "duplicates", "chains", "archive", "outputs"):
        if k not in res:
            errors.append(f"result.{k} missing")

    manifest = load_json(d / "manifest.json", errors)
    operations = load_json(d / "operations.json", errors)
    chains = load_json(d / "version_chains.json", errors)
    broken = load_json(d / "broken_links.json", errors)
    recovery = load_json(d / "recovery_plan.json", errors)
    index_obj = load_json(d / "index.json", errors)

    files = []
    if isinstance(manifest, dict):
        files = manifest.get("files")
        if not isinstance(files, list):
            errors.append("manifest.files missing")
            files = []
        for e in files:
            for k in ("path", "size", "sha256", "mtime", "file_type", "encoding"):
                if k not in e:
                    errors.append(f"manifest file entry missing {k}: {e.get('path')}")
            if isinstance(e.get("sha256"), str) and len(e["sha256"]) != 64:
                errors.append(f"invalid sha256 length for {e.get('path')}")
            if isinstance(e.get("metadata"), dict):
                srcs = e.get("metadata_sources")
                if not isinstance(srcs, dict):
                    errors.append(f"metadata_sources missing for {e.get('path')}")
                else:
                    for mk in e["metadata"]:
                        if mk not in srcs:
                            errors.append(f"metadata field '{mk}' missing provenance in {e.get('path')}")
        counts = res.get("counts", {})
        if counts.get("scanned_files") != len(files):
            errors.append("counts.scanned_files != manifest file count")
        if counts.get("scanned_bytes") != sum(e.get("size", 0) for e in files):
            errors.append("counts.scanned_bytes != sum of manifest sizes")
    else:
        errors.append("manifest.json missing/invalid")

    ops = []
    if isinstance(operations, dict):
        ops = operations.get("operations")
        if not isinstance(ops, list):
            errors.append("operations.operations missing")
            ops = []
        seen_applied_targets = set()
        for op in ops:
            st = op.get("status")
            if st not in OP_STATUSES:
                errors.append(f"invalid operation status: {st!r}")
            if st in APPLIED_OP_STATUSES:
                tgt_rel = op.get("target", "")
                if tgt_rel in seen_applied_targets:
                    errors.append(f"duplicate applied target path: {tgt_rel}")
                seen_applied_targets.add(tgt_rel)
                tgt = d / "organized" / tgt_rel
                if not tgt.is_file():
                    errors.append(f"operation target missing on disk: {tgt_rel}")
                elif verify_hashes:
                    actual_sha = sha256_file(tgt)
                    if actual_sha != op.get("sha256"):
                        errors.append(f"disk sha256 mismatch for {tgt_rel}: expected {op.get('sha256')}, got {actual_sha}")
    else:
        errors.append("operations.json missing/invalid")

    if isinstance(chains, dict):
        ch = chains.get("chains")
        if not isinstance(ch, list):
            errors.append("version_chains.chains missing")
        else:
            for c in ch:
                vers = c.get("versions")
                if not vers:
                    errors.append("version chain without versions")
                else:
                    latests = [v for v in vers if v.get("is_latest")]
                    if len(latests) != 1:
                        errors.append(f"version chain {c.get('base')} must have exactly 1 is_latest, got {len(latests)}")
    else:
        errors.append("version_chains.json missing/invalid")

    if not isinstance(broken, dict) or "broken_links" not in broken:
        errors.append("broken_links.json missing or malformed")
    if not isinstance(recovery, dict) or "actions" not in recovery:
        errors.append("recovery_plan.json missing or malformed")
    if not isinstance(index_obj, dict) or "files" not in index_obj:
        errors.append("index.json missing or malformed")

    # Validate provenance_ledger.jsonl
    ledger_path = d / "provenance_ledger.jsonl"
    if not ledger_path.is_file():
        errors.append("provenance_ledger.jsonl missing")
    else:
        for lineno, line in enumerate(ledger_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                if not isinstance(rec, dict) or "ts" not in rec or "action" not in rec:
                    errors.append(f"provenance_ledger.jsonl L{lineno} missing ts/action")
            except json.JSONDecodeError as exc:
                errors.append(f"provenance_ledger.jsonl L{lineno} invalid JSON: {exc}")

    # Validate metadata_catalog.csv hygiene
    csv_path = d / "metadata_catalog.csv"
    if not csv_path.is_file():
        errors.append("metadata_catalog.csv missing")
    else:
        with open(csv_path, "r", encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        if not rows:
            errors.append("metadata_catalog.csv has no header")
        else:
            ncols = len(rows[0])
            for idx, r in enumerate(rows[1:], 2):
                if len(r) != ncols:
                    errors.append(f"metadata_catalog.csv row {idx} has {len(r)} cols, expected {ncols}")
            if len(rows) - 1 != len(files):
                errors.append(f"metadata_catalog.csv row count {len(rows) - 1} != manifest file count {len(files)}")

    if not (d / "HANDOFF_REPORT.md").is_file():
        errors.append("HANDOFF_REPORT.md missing")

    # Verify archive.zip integrity when present
    arch = res.get("archive")
    zpath = d / "archive.zip"
    if isinstance(arch, dict) and arch.get("verified") is True:
        if not zpath.is_file():
            errors.append("archive.zip declared verified but missing on disk")
        elif verify_hashes:
            try:
                with zipfile.ZipFile(zpath, "r") as zf:
                    names = [i.filename for i in zf.infolist()]
                    if len(names) != len(set(names)):
                        errors.append("archive.zip contains duplicate member entries")
                    if "MANIFEST.json" not in names:
                        errors.append("archive.zip missing MANIFEST.json")
                    else:
                        zm = json.loads(zf.read("MANIFEST.json").decode("utf-8"))
                        for item in zm.get("files", []):
                            if item["path"] not in names:
                                errors.append(f"archive.zip missing member {item['path']}")
                                continue
                            with zf.open(item["path"], "r") as ms:
                                h = sha256_stream(ms)
                            if h != item["sha256"]:
                                errors.append(f"archive.zip member sha256 mismatch: {item['path']}")
            except Exception as exc:
                errors.append(f"archive.zip verification error: {exc}")

    # Honest status consistency checks
    res_errors = result.get("errors")
    if isinstance(res_errors, list):
        if any(e.get("code") == "input_missing" for e in res_errors) and result.get("status") != "input_error":
            errors.append("input_missing error present but status != input_error")
        if res_errors and result.get("status") == "answered":
            errors.append("errors non-empty but status reported as answered")
    counts = res.get("counts", {})
    if counts.get("operations_failed", 0) > 0 and result.get("status") == "answered":
        errors.append("operations_failed > 0 but status reported as answered")
    if isinstance(arch, dict) and arch.get("verified") is False and result.get("status") == "answered":
        errors.append("archive.verified is False but status reported as answered")

    # Standard envelope checks
    if not isinstance(result.get("claims"), list) or not result["claims"]:
        errors.append("claims missing or empty")
    else:
        for c in result["claims"]:
            for k in ("id", "text", "evidence", "location"):
                if k not in c:
                    errors.append(f"claim missing {k}")
    if not isinstance(result.get("uncertainties"), list):
        errors.append("uncertainties missing")
    if not isinstance(result.get("sources"), list) or not result["sources"]:
        errors.append("sources missing")
    if not isinstance(result.get("errors"), list):
        errors.append("errors missing")

    # Optional case.json output_contract validation
    if case_path:
        case_obj = load_json(case_path, errors)
        if isinstance(case_obj, dict):
            expected_id = case_obj.get("case_id") or case_obj.get("id")
            if expected_id and result.get("case_id") != str(expected_id):
                errors.append(f"case_id mismatch: result={result.get('case_id')!r}, case={expected_id!r}")
            for fname in contract_field_names(case_obj.get("output_contract")):
                if fname not in result:
                    errors.append(f"output_contract field missing in result.json: {fname}")

    return {"valid": not errors, "errors": errors, "warnings": warnings}


def compare_with_official(report, directory, official_path):
    """Compare result.json against an official example/expected result JSON."""
    result = load_json(Path(directory) / "result.json", report["errors"])
    official = load_json(official_path, report["errors"])
    if not isinstance(result, dict) or official is None:
        report["errors"].append("cannot compare: result or official JSON missing")
        report["valid"] = False
        return report
    if isinstance(official, list):
        names = [str(x) for x in official]
    elif isinstance(official, dict):
        names = list(official.keys())
    else:
        report["errors"].append("official JSON must be an object or a list of field names")
        report["valid"] = False
        return report
    for name in names:
        if name not in result:
            report["errors"].append(f"official field missing in result: {name}")
            report["valid"] = False
    if isinstance(official, dict):
        for name, expected in official.items():
            if name in result and result.get(name) != expected:
                if isinstance(expected, dict) and isinstance(result.get(name), dict):
                    for k, v in expected.items():
                        if k not in result[name]:
                            report["errors"].append(f"official nested field missing: {name}.{k}")
                            report["valid"] = False
                        elif result[name][k] != v:
                            report["errors"].append(f"official nested field mismatch: {name}.{k}")
                            report["valid"] = False
                else:
                    report["errors"].append(f"official field value mismatch: {name}")
                    report["valid"] = False
    return report


def check_package(pkg_dir):
    """Verify Harbor Skill submission constraints on a package directory."""
    pkg = Path(pkg_dir)
    errors, warnings = [], []
    if not pkg.is_dir():
        return {"valid": False, "errors": [f"package dir not found: {pkg}"], "warnings": []}

    file_count = 0
    total_bytes = 0
    for dirpath, dirnames, filenames in os.walk(pkg, followlinks=False):
        if "__pycache__" in dirnames:
            errors.append(f"__pycache__ directory found under {dirpath}")
        for d in dirnames:
            if os.path.islink(os.path.join(dirpath, d)):
                errors.append(f"symlink directory forbidden: {os.path.join(dirpath, d)}")
        for fn in filenames:
            full = Path(dirpath) / fn
            rel = str(full.relative_to(pkg)).replace("\\", "/")
            if os.path.islink(full):
                errors.append(f"symlink file forbidden: {rel}")
                continue
            if fn.endswith((".pyc", ".pyo", ".pdf", ".docx", ".pptx", ".xlsx", ".zip", ".png", ".jpg", ".exe", ".so", ".dll")):
                errors.append(f"binary or bytecode file forbidden in submission package: {rel}")
                continue
            if full.suffix.lower() not in ALLOWED_PACKAGE_EXTS:
                errors.append(f"file extension not in strict text whitelist: {rel}")
                continue
            file_count += 1
            sz = full.stat().st_size
            total_bytes += sz
            if sz > 500 * 1024:
                errors.append(f"file exceeds 500 KB limit: {rel} ({sz} bytes)")
            raw = full.read_bytes()
            if b"\x00" in raw:
                errors.append(f"null byte detected (binary file): {rel}")
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                errors.append(f"file is not valid UTF-8 text: {rel}")
                continue
            for pat in SECRET_PATTERNS:
                if pat.search(text):
                    errors.append(f"potential secret pattern matched in {rel}")

    if file_count > 48:
        errors.append(f"file count {file_count} exceeds strict cap 48 (Harbor max 50)")
    if total_bytes >= int(1.8 * 1024 * 1024):
        errors.append(f"total bytes {total_bytes} exceeds strict cap 1.8 MB (Harbor max 2 MB)")

    # Required files & frontmatter checks
    skill_md = pkg / "SKILL.md"
    if not skill_md.is_file():
        errors.append("SKILL.md missing")
    else:
        stext = skill_md.read_text(encoding="utf-8")
        fm = re.match(r"^---\r?\n(.*?)\r?\n---", stext, flags=re.S)
        if not fm:
            errors.append("SKILL.md missing YAML frontmatter")
        else:
            body = fm.group(1)
            if not re.search(r"(?m)^name:\s*\S+", body):
                errors.append("SKILL.md frontmatter missing 'name'")
            if not re.search(r"(?m)^description:\s*\S+", body):
                errors.append("SKILL.md frontmatter missing 'description'")

    sub_md = pkg / "SUBMISSION.md"
    if not sub_md.is_file():
        errors.append("SUBMISSION.md missing")
    else:
        sub_text = sub_md.read_text(encoding="utf-8")
        for sec in ("好任务", "好作品", "好效果"):
            if sec not in sub_text:
                errors.append(f"SUBMISSION.md missing required section '{sec}'")

    gh_file = pkg / "GITHUB_URL.txt"
    if not gh_file.is_file():
        errors.append("GITHUB_URL.txt missing")
    else:
        first_line = gh_file.read_text(encoding="utf-8").splitlines()[0].strip() if gh_file.read_text(encoding="utf-8").splitlines() else ""
        if not first_line.startswith("https://github.com/"):
            errors.append(f"GITHUB_URL.txt first line must be a GitHub URL, got: {first_line!r}")

    return {
        "valid": not errors,
        "file_count": file_count,
        "total_bytes": total_bytes,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validate filelib outputs or Skill package hygiene")
    ap.add_argument("--dir", help="output directory to validate")
    ap.add_argument("--case", help="optional case.json to verify case_id and output_contract")
    ap.add_argument("--compare-official", help="optional official result JSON to compare against")
    ap.add_argument("--no-verify-hashes", action="store_true", help="skip disk & zip SHA-256 re-verification")
    ap.add_argument("--check-package", help="audit a Skill submission directory against Harbor rules")
    args = ap.parse_args(argv)

    if args.check_package:
        rep = check_package(args.check_package)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["valid"] else 1

    if not args.dir:
        ap.error("either --dir or --check-package is required")

    report = validate(args.dir, verify_hashes=not args.no_verify_hashes, case_path=args.case)
    if args.compare_official:
        report = compare_with_official(report, args.dir, args.compare_official)
    report["valid"] = not report["errors"]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
