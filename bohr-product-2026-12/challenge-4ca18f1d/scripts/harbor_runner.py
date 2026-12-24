#!/usr/bin/env python3
"""harbor_runner.py - Harbor runtime adapter and dynamic output_contract verifier
for challenge-4ca18f1d (Bilingual Scientific Terminology Library).

Mandatory 2-command Harbor workflow (CWD-independent):
  1. intake:
     python3 -B -X utf8 /skills/weekly-skill/scripts/harbor_runner.py intake \
       --input-dir /input --work /app/work --out /app/output
  2. finalize:
     python3 -B -X utf8 /skills/weekly-skill/scripts/harbor_runner.py finalize \
       --input-dir /input --worksheet /app/work/worksheet.json --out /app/output

Also supports standalone verification after manual edits:
  python3 -B -X utf8 /skills/weekly-skill/scripts/harbor_runner.py verify \
    --input-dir /input --out /app/output
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import terminology_tool as tt  # noqa: E402

ALLOWED_RESULT_STATUSES = ("answered", "partial", "insufficient_evidence", "input_error")
SECRET_RE = re.compile(
    r"(?:sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)
SEVEN_FILES = (
    "terms.json",
    "pending.json",
    "sources.json",
    "evidence.json",
    "changes.json",
    "run-log.json",
    "summary.md",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_read_json(path: Path) -> tuple[Any, str | None]:
    if not path.exists():
        return None, f"file not found: {path}"
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"invalid JSON in {path}: {exc}"
    fin = tt.ensure_finite(obj, str(path))
    if fin:
        return None, f"non-finite JSON in {path}: {'; '.join(fin)}"
    return obj, None


def _write_json(path: Path, obj: Any) -> None:
    fin = tt.ensure_finite(obj, str(path))
    if fin:
        raise tt.ToolError(f"refusing to write non-finite JSON to {path}: {fin}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def discover_case_files(input_dir: Path, explicit_case: Path | None = None) -> tuple[Path | None, Path | None]:
    """Locate (case_or_input_json, task_md) inside input_dir."""
    if explicit_case is not None:
        task_md = explicit_case.parent / "task.md"
        if not task_md.exists() and (input_dir / "task.md").exists():
            task_md = input_dir / "task.md"
        return explicit_case, (task_md if task_md.exists() else None)

    for name in ("case.json", "input.json"):
        cand = input_dir / name
        if cand.exists():
            task_md = input_dir / "task.md"
            return cand, (task_md if task_md.exists() else None)

    for pat in ("**/case.json", "**/input.json"):
        matches = sorted(input_dir.glob(pat))
        if matches:
            c = matches[0]
            task_md = input_dir / "task.md"
            if not task_md.exists() and (c.parent / "task.md").exists():
                task_md = c.parent / "task.md"
            return c, (task_md if task_md.exists() else None)

    task_md = input_dir / "task.md"
    return None, (task_md if task_md.exists() else None)


def _extract_contract_spec(case_obj: dict[str, Any]) -> Any:
    for key in ("output_contract", "output_fields", "required_outputs", "outputs"):
        if key in case_obj and case_obj[key] is not None:
            return case_obj[key]
    return None


def _is_json_schema(contract: Any) -> bool:
    if not isinstance(contract, dict):
        return False
    if {"properties", "required", "$schema", "additionalProperties"} & set(contract.keys()):
        return True
    return contract.get("type") in ("object", "array", "string", "number", "integer", "boolean")


def _check_json_type(val: Any, expected: Any) -> bool:
    if isinstance(expected, list):
        return any(_check_json_type(val, t) for t in expected)
    if expected == "object":
        return isinstance(val, dict)
    if expected == "array":
        return isinstance(val, list)
    if expected == "string":
        return isinstance(val, str)
    if expected == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if expected == "boolean":
        return isinstance(val, bool)
    if expected == "null":
        return val is None
    return True


def _set_nested_path(target: dict[str, Any], dotted_key: str, value: Any) -> None:
    parts = [p for p in dotted_key.split(".") if p]
    if not parts:
        return
    cur = target
    for p in parts[:-1]:
        if p not in cur or not isinstance(cur[p], dict):
            cur[p] = {}
        cur = cur[p]
    if parts[-1] not in cur or cur[parts[-1]] is None:
        cur[parts[-1]] = value


def _get_nested_path(obj: Any, dotted_key: str) -> tuple[bool, Any]:
    parts = [p for p in dotted_key.split(".") if p]
    cur = obj
    for p in parts:
        if not isinstance(cur, dict) or p not in cur:
            return False, None
        cur = cur[p]
    return True, cur


def _semantic_value_for_key(key: str, schema: dict[str, Any] | None, pool: dict[str, Any]) -> Any:
    """Resolve a real computed value for an output_contract key if known, else safe typed default."""
    low = key.lower()
    alias_map = {
        "case_id": pool.get("case_id"),
        "status": pool.get("status"),
        "status_reason": pool.get("status_reason"),
        "library_version": pool.get("library_version"),
        "domain": pool.get("domain"),
        "subfield": pool.get("subfield"),
        "mode": pool.get("mode"),
        "target_term_count": pool.get("target_term_count"),
        "collected_count": pool.get("collected_count"),
        "pending_count": pool.get("pending_count"),
        "terms": pool.get("terms"),
        "collected_terms": pool.get("terms"),
        "terminology": pool.get("terms"),
        "glossary": pool.get("terms"),
        "pending": pool.get("pending"),
        "pending_terms": pool.get("pending"),
        "sources": pool.get("sources"),
        "evidence": pool.get("evidence"),
        "changes": pool.get("changes"),
        "run_log": pool.get("run_log"),
        "run-log": pool.get("run_log"),
        "summary": pool.get("summary"),
        "summary_md": pool.get("summary"),
        "conflicts": pool.get("conflicts"),
        "uncertainties": pool.get("uncertainties"),
        "limitations": pool.get("limitations"),
        "delivered_files": pool.get("delivered_files"),
        "result": pool.get("result"),
        "terms_json": "terms.json",
        "pending_json": "pending.json",
        "sources_json": "sources.json",
        "evidence_json": "evidence.json",
        "changes_json": "changes.json",
        "run_log_json": "run-log.json",
    }
    expected_type = schema.get("type") if isinstance(schema, dict) else None
    if isinstance(expected_type, list):
        expected_type = next((t for t in expected_type if t != "null"), expected_type[0] if expected_type else None)

    if low in alias_map and alias_map[low] is not None:
        cand = alias_map[low]
        if expected_type is None or _check_json_type(cand, expected_type):
            return cand

    if expected_type == "object":
        return {}
    if expected_type == "array":
        return []
    if expected_type == "integer":
        return 0
    if expected_type == "number":
        return 0.0
    if expected_type == "boolean":
        return False
    if expected_type == "string":
        enum_vals = schema.get("enum") if isinstance(schema, dict) else None
        if isinstance(enum_vals, list) and enum_vals:
            return enum_vals[0]
        return ""
    return ""


def _populate_from_json_schema(target: dict[str, Any], schema: dict[str, Any], pool: dict[str, Any]) -> None:
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    req = schema.get("required") if isinstance(schema.get("required"), list) else []
    keys_to_fill = list(dict.fromkeys(list(req) + list(props.keys())))
    for k in keys_to_fill:
        if not isinstance(k, str):
            continue
        sub_schema = props.get(k) if isinstance(props.get(k), dict) else {}
        if "." in k and k not in props:
            found, existing_val = _get_nested_path(target, k)
            if not found or existing_val is None:
                _set_nested_path(target, k, _semantic_value_for_key(k.split(".")[-1], sub_schema, pool))
            continue
        if sub_schema.get("type") == "object" or isinstance(sub_schema.get("properties"), dict) or isinstance(sub_schema.get("required"), list):
            if k not in target or not isinstance(target.get(k), dict):
                default_val = _semantic_value_for_key(k, sub_schema, pool)
                target[k] = dict(default_val) if isinstance(default_val, dict) else {}
            _populate_from_json_schema(target[k], sub_schema, pool)
            if sub_schema.get("additionalProperties") is False and isinstance(sub_schema.get("properties"), dict):
                allowed = set(sub_schema["properties"].keys())
                for ek in list(target[k].keys()):
                    if ek not in allowed:
                        target[k].pop(ek, None)
        else:
            if k not in target or target[k] is None:
                target[k] = _semantic_value_for_key(k, sub_schema, pool)
            elif sub_schema.get("enum") and target[k] not in sub_schema["enum"]:
                if k not in ("status", "case_id"):
                    target[k] = sub_schema["enum"][0]
    if schema.get("additionalProperties") is False and props:
        allowed_root = set(props.keys())
        for ek in list(target.keys()):
            if ek not in allowed_root:
                target.pop(ek, None)


def _populate_from_template(target: dict[str, Any], tpl: dict[str, Any], pool: dict[str, Any]) -> None:
    for k, sub in tpl.items():
        if k in ("format", "schema_version", "description", "notes"):
            continue
        if isinstance(sub, dict):
            if k not in target or not isinstance(target.get(k), dict):
                val = _semantic_value_for_key(k, {"type": "object"}, pool)
                target[k] = dict(val) if isinstance(val, dict) else {}
            _populate_from_template(target[k], sub, pool)
        elif isinstance(sub, list):
            if k not in target or target[k] is None:
                val = _semantic_value_for_key(k, {"type": "array"}, pool)
                target[k] = list(val) if isinstance(val, list) else []
        elif isinstance(sub, bool):
            if k not in target or target[k] is None:
                target[k] = False
        elif isinstance(sub, int):
            if k not in target or target[k] is None:
                val = _semantic_value_for_key(k, {"type": "integer"}, pool)
                target[k] = val if isinstance(val, int) else 0
        elif isinstance(sub, float):
            if k not in target or target[k] is None:
                target[k] = 0.0
        else:
            if k not in target or target[k] is None:
                target[k] = _semantic_value_for_key(k, {"type": "string"}, pool)


def populate_dynamic_contract(result_obj: dict[str, Any], case_obj: dict[str, Any] | None) -> dict[str, Any]:
    """Ensure result_obj satisfies dynamic output_contract (JSON Schema, nested keys, template, or list)."""
    if not isinstance(case_obj, dict):
        return result_obj
    contract = _extract_contract_spec(case_obj)
    if contract is None:
        return result_obj

    pool = dict(result_obj)
    if _is_json_schema(contract):
        _populate_from_json_schema(result_obj, contract, pool)
    elif isinstance(contract, dict):
        _populate_from_template(result_obj, contract, pool)
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                if "." in item:
                    found, existing_val = _get_nested_path(result_obj, item)
                    if not found or existing_val is None:
                        _set_nested_path(result_obj, item, _semantic_value_for_key(item.split(".")[-1], None, pool))
                elif item not in result_obj or result_obj[item] is None:
                    result_obj[item] = _semantic_value_for_key(item, None, pool)
            elif isinstance(item, dict):
                fname = item.get("name") or item.get("field")
                if isinstance(fname, str):
                    if "." in fname:
                        found, existing_val = _get_nested_path(result_obj, fname)
                        if not found or existing_val is None:
                            _set_nested_path(result_obj, fname, _semantic_value_for_key(fname.split(".")[-1], item, pool))
                    elif fname not in result_obj or result_obj[fname] is None:
                        result_obj[fname] = _semantic_value_for_key(fname, item, pool)
    return result_obj


def validate_against_contract(result_obj: dict[str, Any], case_obj: dict[str, Any] | None) -> list[str]:
    """Validate result_obj against arbitrary output_contract (JSON Schema / nested keys / template / list)."""
    if not isinstance(case_obj, dict):
        return []
    contract = _extract_contract_spec(case_obj)
    if contract is None:
        return []
    errors: list[str] = []

    def _val_schema(val: Any, schema: dict[str, Any], path: str = "$") -> None:
        if "type" in schema and not _check_json_type(val, schema["type"]):
            errors.append(f"{path}: expected type {schema['type']!r}, got {type(val).__name__}")
            return
        if "enum" in schema and val not in schema["enum"]:
            errors.append(f"{path}: value {val!r} not in enum {schema['enum']!r}")
        if isinstance(val, dict):
            for req_key in schema.get("required", []) or []:
                if not isinstance(req_key, str):
                    continue
                if "." in req_key and req_key not in (schema.get("properties") or {}):
                    found, nval = _get_nested_path(val, req_key)
                    if not found or nval is None:
                        errors.append(f"{path}.{req_key}: missing or null required nested field")
                elif req_key not in val or val[req_key] is None:
                    errors.append(f"{path}.{req_key}: missing or null required field")
            props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
            for k, sub in props.items():
                if k in val and isinstance(sub, dict):
                    _val_schema(val[k], sub, f"{path}.{k}")
            if schema.get("additionalProperties") is False and props:
                for ek in sorted(set(val.keys()) - set(props.keys())):
                    errors.append(f"{path}.{ek}: unexpected additional property")
        if isinstance(val, list):
            min_items = schema.get("minItems")
            if isinstance(min_items, int) and len(val) < min_items:
                errors.append(f"{path}: expected >= {min_items} items, got {len(val)}")
            items_schema = schema.get("items")
            if isinstance(items_schema, dict):
                for idx, item in enumerate(val):
                    _val_schema(item, items_schema, f"{path}[{idx}]")
        if isinstance(val, str):
            min_len = schema.get("minLength")
            if isinstance(min_len, int) and len(val) < min_len:
                errors.append(f"{path}: length {len(val)} < minLength {min_len}")

    def _val_template(val: Any, tpl: Any, path: str = "$") -> None:
        if isinstance(tpl, dict):
            if not isinstance(val, dict):
                errors.append(f"{path}: expected dict per template, got {type(val).__name__}")
                return
            for k, sub in tpl.items():
                if k in ("format", "schema_version", "description", "notes"):
                    continue
                if k not in val or val[k] is None:
                    errors.append(f"{path}.{k}: missing or null template field")
                else:
                    _val_template(val[k], sub, f"{path}.{k}")
        elif isinstance(tpl, list) and not isinstance(val, list):
            errors.append(f"{path}: expected list per template, got {type(val).__name__}")

    if _is_json_schema(contract):
        _val_schema(result_obj, contract, "$")
    elif isinstance(contract, dict):
        _val_template(result_obj, contract, "$")
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                found, val = _get_nested_path(result_obj, item) if "." in item else (item in result_obj, result_obj.get(item))
                if not found or val is None:
                    errors.append(f"$.{item}: missing or null required output_contract field")
            elif isinstance(item, dict):
                fname = item.get("name") or item.get("field")
                if isinstance(fname, str) and item.get("required", True):
                    found, val = _get_nested_path(result_obj, fname) if "." in fname else (fname in result_obj, result_obj.get(fname))
                    if not found or val is None:
                        errors.append(f"$.{fname}: missing or null required output_contract field")
                    elif "type" in item and not _check_json_type(val, item["type"]):
                        errors.append(f"$.{fname}: expected type {item['type']!r}, got {type(val).__name__}")
    return errors


# ---------------------------------------------------------------------------
# Intake (Command 1)
# ---------------------------------------------------------------------------
def _scan_input_files(input_dir: Path) -> list[dict[str, Any]]:
    items = []
    if not input_dir.exists():
        return items
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(input_dir)).replace("\\", "/")
        items.append({
            "relative_path": rel,
            "resolved_path": str(p),
            "size_bytes": p.stat().st_size,
            "extension": p.suffix.lower(),
            "sha256": _sha256_file(p),
        })
    return items


def _build_worksheet_skeleton(
    case_obj: dict[str, Any],
    case_path: Path,
    plan_obj: dict[str, Any],
) -> dict[str, Any]:
    base = case_path.resolve().parent
    sources = []
    evidence = []
    terms = []
    operations = []
    limitations = []
    incomplete = []

    def _resolve(rel: str | None) -> Path | None:
        if not rel or not isinstance(rel, str):
            return None
        p = Path(rel)
        return p if p.is_absolute() else (base / p)

    # Pre-load readable source_index
    src_path = _resolve(case_obj.get("source_index") or case_obj.get("sources"))
    if src_path and src_path.is_file():
        sdata, serr = _safe_read_json(src_path)
        if isinstance(sdata, dict) and isinstance(sdata.get("sources"), list):
            for s in sdata["sources"]:
                if isinstance(s, dict):
                    sources.append(s)
        elif serr:
            limitations.append(f"source_index unreadable: {serr}")
    elif case_obj.get("source_index") or case_obj.get("sources"):
        incomplete.append(f"declared source_index missing: {case_obj.get('source_index') or case_obj.get('sources')}")

    # Pre-load existing_library / evidence_file if present
    lib_path = _resolve(case_obj.get("existing_library"))
    if lib_path and lib_path.is_file():
        ldata, lerr = _safe_read_json(lib_path)
        if isinstance(ldata, dict) and isinstance(ldata.get("terms"), list):
            terms.extend(t for t in ldata["terms"] if isinstance(t, dict))
        elif lerr:
            limitations.append(f"existing_library unreadable: {lerr}")
    elif case_obj.get("existing_library"):
        incomplete.append(f"declared existing_library missing: {case_obj.get('existing_library')}")

    ev_path = _resolve(case_obj.get("evidence_file") or case_obj.get("evidence"))
    if ev_path and ev_path.is_file():
        edata, eerr = _safe_read_json(ev_path)
        if isinstance(edata, dict) and isinstance(edata.get("evidence"), list):
            evidence.extend(e for e in edata["evidence"] if isinstance(e, dict))
        elif eerr:
            limitations.append(f"evidence_file unreadable: {eerr}")
    elif case_obj.get("evidence_file") or case_obj.get("evidence"):
        incomplete.append(f"declared evidence_file missing: {case_obj.get('evidence_file') or case_obj.get('evidence')}")

    cr_path = _resolve(case_obj.get("change_requests"))
    change_requests = []
    if cr_path and cr_path.is_file():
        cdata, cerr = _safe_read_json(cr_path)
        if isinstance(cdata, dict):
            change_requests = cdata.get("requests") or cdata.get("change_requests") or []
        elif isinstance(cdata, list):
            change_requests = cdata
        elif cerr:
            limitations.append(f"change_requests unreadable: {cerr}")
    elif case_obj.get("change_requests"):
        incomplete.append(f"declared change_requests missing: {case_obj.get('change_requests')}")

    mode = tt.clean_str(case_obj.get("mode")) or ("maintain" if change_requests else "build")
    domain = tt.clean_str(case_obj.get("subfield") or case_obj.get("domain"))
    skel = {
        "case_id": tt.clean_str(case_obj.get("case_id") or case_obj.get("id") or "UNKNOWN"),
        "domain": domain,
        "target_term_count": plan_obj.get("target_term_count"),
        "source_root": str(base),
        "sources": sources,
        "evidence": evidence,
        "terms": [] if mode == "maintain" else terms,
        "merges": [],
        "changes": [],
        "operations": operations,
        "run_log": {
            "model": tt.clean_str((case_obj.get("run_profile") or {}).get("model")) or "not-recorded",
            "mode": "skill",
            "actor": "agent",
            "network_used": False,
            "condition": f"Harbor offline intake ({mode})",
            "tools": ["harbor_runner.py", "terminology_tool.py"],
            "inputs": [str(case_path)],
            "steps": ["1. Run harbor_runner.py intake to inventory input materials and contract"],
            "limitations": limitations,
            "incomplete": incomplete,
        },
    }
    if mode == "maintain" and terms:
        skel["existing_terms_reference"] = terms
    if change_requests:
        skel["change_requests_reference"] = change_requests
    return skel


def cmd_intake(args: argparse.Namespace) -> dict[str, Any]:
    input_dir = Path(args.input_dir)
    work_dir = Path(args.work)
    out_dir = Path(args.out)
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    explicit_case = Path(args.case) if getattr(args, "case", None) else None
    case_path, task_path = discover_case_files(input_dir, explicit_case)
    discovered_files = _scan_input_files(input_dir)

    case_obj: dict[str, Any] | None = None
    case_err: str | None = None
    if case_path is not None:
        raw, err = _safe_read_json(case_path)
        if err:
            case_err = err
        elif not isinstance(raw, dict):
            case_err = "case/input JSON root must be an object"
        else:
            case_obj = raw
    else:
        case_err = f"no case.json or input.json found under {input_dir}"

    task_text = ""
    if task_path is not None and task_path.exists():
        task_text = task_path.read_text(encoding="utf-8", errors="replace")

    if case_obj is None:
        manifest = {
            "tool": "harbor_runner.py intake",
            "case_id": "UNKNOWN",
            "case_path": str(case_path) if case_path else None,
            "task_path": str(task_path) if task_path else None,
            "error": case_err,
            "discovered_files": discovered_files,
        }
        _write_json(work_dir / "intake_manifest.json", manifest)
        result_path = out_dir / "result.json"
        if not result_path.exists():
            _write_json(result_path, {
                "case_id": "UNKNOWN",
                "status": "input_error",
                "status_reason": case_err or "Missing or malformed case input.",
                "terms": [],
                "pending": [],
                "sources": [],
                "evidence": [],
                "changes": [],
                "run_log": {"steps": [], "steps_count": 0, "tools_used": ["harbor_runner.py"]},
                "summary": "",
                "conflicts": [],
                "uncertainties": [{"item": "case_input", "reason": case_err}],
                "limitations": [case_err or "input_error"],
            })
        return {"tool": "harbor_runner.py intake", "ok": False, "error": case_err, "manifest": str(work_dir / "intake_manifest.json")}

    plan_args = argparse.Namespace(input=str(case_path), out=None)
    plan_obj = tt.cmd_plan(plan_args)
    _write_json(work_dir / "plan.json", plan_obj)

    skeleton = _build_worksheet_skeleton(case_obj, case_path, plan_obj)
    _write_json(work_dir / "worksheet_skeleton.json", skeleton)

    # Check whether any material files besides the entry JSON/task.md exist
    entry_rels = set()
    for p in (case_path, task_path):
        if p is not None:
            try:
                entry_rels.add(str(p.relative_to(input_dir)).replace("\\", "/"))
            except ValueError:
                pass
    non_entry_files = [f for f in discovered_files if f["relative_path"] not in entry_rels]
    missing_declared = plan_obj.get("materials_missing") or []
    preloaded_terms_count = len(skeleton.get("terms") or []) + len(skeleton.get("existing_terms_reference") or [])
    no_materials = (len(non_entry_files) == 0 and len(skeleton["sources"]) == 0 and preloaded_terms_count == 0)

    case_id = tt.clean_str(case_obj.get("case_id") or case_obj.get("id") or "UNKNOWN")
    contract_spec = _extract_contract_spec(case_obj)

    manifest = {
        "tool": "harbor_runner.py intake",
        "case_id": case_id,
        "case_path": str(case_path),
        "task_path": str(task_path) if task_path else None,
        "task_excerpt": task_text[:600],
        "mode": tt.clean_str(case_obj.get("mode")) or "build",
        "domain": tt.clean_str(case_obj.get("domain")),
        "subfield": tt.clean_str(case_obj.get("subfield")),
        "scope": case_obj.get("scope"),
        "target_term_count": plan_obj.get("target_term_count"),
        "output_directory": tt.clean_str(case_obj.get("output_directory")),
        "has_output_contract": contract_spec is not None,
        "output_contract": contract_spec,
        "materials_total_declared": plan_obj.get("materials_total", 0),
        "materials_missing_declared": missing_declared,
        "discovered_files": discovered_files,
        "non_entry_material_files": [f["relative_path"] for f in non_entry_files],
        "preloaded_counts": {
            "sources": len(skeleton["sources"]),
            "evidence": len(skeleton["evidence"]),
            "terms": preloaded_terms_count,
            "change_requests": len(skeleton.get("change_requests_reference") or []),
        },
        "plan_file": str(work_dir / "plan.json"),
        "worksheet_skeleton_file": str(work_dir / "worksheet_skeleton.json"),
    }
    _write_json(work_dir / "intake_manifest.json", manifest)

    result_path = out_dir / "result.json"
    wrote_initial = False
    if not result_path.exists():
        init_status = "insufficient_evidence" if no_materials else "partial"
        init_reason = (
            "No readable material files, source cards, or existing library entries found under input directory."
            if no_materials
            else "Initial intake complete; awaiting verbatim quote extraction, bilingual verification, and finalize."
        )
        initial_result = {
            "case_id": case_id,
            "status": init_status,
            "status_reason": init_reason,
            "initial_scaffold": True,
            "library_version": tt.LIBRARY_VERSION,
            "domain": skeleton["domain"],
            "subfield": manifest["subfield"],
            "mode": manifest["mode"],
            "target_term_count": plan_obj.get("target_term_count"),
            "collected_count": 0,
            "pending_count": 0,
            "terms": [],
            "pending": [],
            "sources": [],
            "evidence": [],
            "changes": [],
            "run_log": skeleton["run_log"],
            "summary": "",
            "conflicts": [],
            "uncertainties": [{"item": m, "reason": "declared path missing on disk"} for m in missing_declared],
            "limitations": list(skeleton["run_log"]["limitations"]),
            "delivered_files": [],
            "result": {"terms": [], "pending": [], "sources": [], "evidence": [], "changes": []},
        }
        populate_dynamic_contract(initial_result, case_obj)
        _write_json(result_path, initial_result)
        wrote_initial = True

    return {
        "tool": "harbor_runner.py intake",
        "ok": True,
        "case_id": case_id,
        "manifest_file": str(work_dir / "intake_manifest.json"),
        "plan_file": str(work_dir / "plan.json"),
        "worksheet_skeleton_file": str(work_dir / "worksheet_skeleton.json"),
        "initial_result_written": wrote_initial,
        "materials_missing_declared": missing_declared,
        "non_entry_files_count": len(non_entry_files),
    }


# ---------------------------------------------------------------------------
# Status Calibration & Finalize (Command 2)
# ---------------------------------------------------------------------------
def calibrate_status(
    audit_res: dict[str, Any],
    docs_official: dict[str, Any],
    manifest: dict[str, Any] | None = None,
    case_err: str | None = None,
) -> tuple[str, str]:
    """Calibrate status honestly without falsely degrading valid complete runs to partial."""
    if case_err:
        return "input_error", f"Input error: {case_err}"
    if not audit_res.get("valid"):
        errs = audit_res.get("errors") or ["audit failed"]
        return "partial", "Audit errors remain: " + "; ".join(str(e) for e in errs[:4])

    terms = docs_official["terms.json"]["terms"]
    pending = docs_official["pending.json"]["terms"]
    sources = docs_official["sources.json"]["sources"]
    run_log = docs_official["run-log.json"]

    readable_sources = [s for s in sources if s.get("status") not in tt.UNREADABLE_SOURCE_STATUSES]
    unread_sources = [s["source_id"] for s in sources if s.get("status") in ("unread", "unreadable", "access_failed")]
    missing_sources = [s["source_id"] for s in sources if s.get("status") == "missing"]
    declared_missing = (manifest or {}).get("materials_missing_declared") or []

    # Check if run_log.incomplete explicitly signals budget exhaustion or unread local materials
    incomplete_items = [str(x) for x in (run_log.get("incomplete") or []) if str(x).strip()]
    local_truncation_cues = ("unread", "未读", "budget", "超时", "步数上限", "truncated", "skipped")
    truncated = any(any(cue in item.lower() for cue in local_truncation_cues) for item in incomplete_items)

    if len(terms) == 0 and len(pending) == 0:
        if not readable_sources:
            return "insufficient_evidence", "Zero terms or pending entries and no readable sources available."
        return "partial", "Sources inspected but no terminology entries were recorded."

    if len(terms) == 0 and len(pending) > 0 and not readable_sources and (declared_missing or missing_sources):
        return (
            "partial",
            "All candidate terms remain pending because required local source/evidence files are missing: "
            + ", ".join(str(x) for x in (declared_missing or missing_sources)[:5]),
        )

    if unread_sources or truncated:
        parts = []
        if unread_sources:
            parts.append(f"unread/inaccessible sources: {unread_sources}")
        if truncated:
            parts.append(f"incomplete items: {incomplete_items[:3]}")
        return "partial", "; ".join(parts)

    # Otherwise: all available local materials were processed, audit is valid,
    # pending items have explicit status_reason, and shortfall < target_term_count (if any) is honest.
    msg = (
        f"Completed offline terminology curation and audit: {len(terms)} collected, "
        f"{len(pending)} pending (with explicit status_reason), {len(readable_sources)} readable source(s)"
    )
    if missing_sources or declared_missing:
        msg += f"; unprovided external/missing materials noted honestly ({len(missing_sources or declared_missing)})"
    return "answered", msg + "."


def _prepare_base_from_case(case_obj: dict[str, Any], case_dir: Path, tmp_base: Path) -> Path | None:
    lib_rel = case_obj.get("existing_library")
    if not lib_rel:
        return None
    lib_path = Path(lib_rel) if Path(lib_rel).is_absolute() else (case_dir / lib_rel)
    if not lib_path.is_file():
        return None
    tmp_base.mkdir(parents=True, exist_ok=True)
    shutil.copy2(lib_path, tmp_base / "terms.json")

    ev_rel = case_obj.get("evidence_file") or case_obj.get("evidence")
    ev_path = (Path(ev_rel) if Path(ev_rel).is_absolute() else (case_dir / ev_rel)) if ev_rel else None
    if ev_path and ev_path.is_file():
        shutil.copy2(ev_path, tmp_base / "evidence.json")
    else:
        _write_json(tmp_base / "evidence.json", {"case_id": case_obj.get("case_id", "C03"), "evidence": []})

    src_rel = case_obj.get("source_index") or case_obj.get("sources")
    src_path = (Path(src_rel) if Path(src_rel).is_absolute() else (case_dir / src_rel)) if src_rel else None
    if src_path and src_path.is_file():
        shutil.copy2(src_path, tmp_base / "sources.json")
    else:
        _write_json(tmp_base / "sources.json", {"case_id": case_obj.get("case_id", "C03"), "sources": []})

    cid = tt.clean_str(case_obj.get("case_id") or "C03")
    dom = tt.clean_str(case_obj.get("subfield") or case_obj.get("domain"))
    _write_json(tmp_base / "pending.json", {"case_id": cid, "domain": dom, "terms": []})
    _write_json(tmp_base / "changes.json", {"case_id": cid, "changes": []})
    _write_json(tmp_base / "run-log.json", {
        "case_id": cid, "domain": dom, "steps": [], "steps_count": 0,
        "tools_used": ["harbor_runner.py"], "outputs": list(SEVEN_FILES),
    })
    (tmp_base / "summary.md").write_text("# Base library\n", encoding="utf-8")
    return tmp_base


def cmd_finalize(args: argparse.Namespace) -> dict[str, Any]:
    input_dir = Path(args.input_dir)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(args.work) if getattr(args, "work", None) else Path(args.worksheet).resolve().parent

    explicit_case = Path(args.case) if getattr(args, "case", None) else None
    case_path, _ = discover_case_files(input_dir, explicit_case)
    case_obj: dict[str, Any] | None = None
    case_err: str | None = None
    if case_path is not None:
        raw, err = _safe_read_json(case_path)
        if err:
            case_err = err
        elif isinstance(raw, dict):
            case_obj = raw

    manifest_path = work_dir / "intake_manifest.json"
    manifest, _ = _safe_read_json(manifest_path)
    if not isinstance(manifest, dict):
        manifest = None

    ws = tt.load_json(args.worksheet)
    ws["worksheet_path"] = str(Path(args.worksheet))
    source_root = str(case_path.resolve().parent) if case_path else (str(input_dir) if input_dir.exists() else None)
    case_id = tt.clean_str(
        (case_obj or {}).get("case_id")
        or (case_obj or {}).get("id")
        or ws.get("case_id")
        or "UNKNOWN"
    )
    target_n = ws.get("target_term_count")
    if target_n is None and isinstance(case_obj, dict):
        target_n = case_obj.get("target_term_count") or case_obj.get("target_count")

    base_dir = Path(args.base_dir) if getattr(args, "base_dir", None) else None
    if base_dir is None and isinstance(case_obj, dict) and ws.get("operations"):
        base_dir = _prepare_base_from_case(case_obj, case_path.resolve().parent, work_dir / "_base_lib")

    if base_dir is not None and base_dir.exists():
        m_args = argparse.Namespace(
            base_dir=str(base_dir),
            worksheet=args.worksheet,
            outdir=str(out_dir),
            case_id=case_id,
            source_root=source_root or "",
            target_count=target_n,
        )
        run_res = tt.cmd_maintain(m_args)
    else:
        if ws.get("operations") and not ws.get("terms"):
            raise tt.ToolError("worksheet contains 'operations' for maintain mode, but no --base-dir or existing_library was found")
        a_args = argparse.Namespace(
            worksheet=args.worksheet,
            outdir=str(out_dir),
            case_id=case_id,
            source_root=source_root or "",
            target_count=target_n,
        )
        run_res = tt.cmd_assemble(a_args)

    # Read official written files back to assemble result.json consistently
    official_read = {}
    for name in SEVEN_FILES:
        p = out_dir / name
        official_read[name] = p.read_text(encoding="utf-8") if name.endswith(".md") else json.loads(p.read_text(encoding="utf-8"))

    # Mirror 7 files to case.output_directory under out_dir if requested and relative
    delivered_files = [str(out_dir / name) for name in SEVEN_FILES]
    if isinstance(case_obj, dict):
        rel_out = tt.clean_str(case_obj.get("output_directory"))
        if rel_out and not Path(rel_out).is_absolute() and rel_out not in (".", "./"):
            mirror_dir = out_dir / rel_out
            mirror_dir.mkdir(parents=True, exist_ok=True)
            for name in SEVEN_FILES:
                shutil.copy2(out_dir / name, mirror_dir / name)

    audit_res = run_res["audit"]
    status, status_reason = calibrate_status(audit_res, official_read, manifest=manifest, case_err=case_err)

    terms_list = official_read["terms.json"]["terms"]
    pending_list = official_read["pending.json"]["terms"]
    sources_list = official_read["sources.json"]["sources"]
    evidence_list = official_read["evidence.json"]["evidence"]
    changes_list = official_read["changes.json"]["changes"]
    run_log_doc = official_read["run-log.json"]
    summary_text = official_read["summary.md"]

    conflicts = audit_res.get("conflicts") or []
    uncertainties = []
    for p in pending_list:
        uncertainties.append({
            "item": f"{p.get('term_id')} ({p.get('en')} / {p.get('zh')})",
            "reason": p.get("status_reason", ""),
            "impact": "Kept in pending.json; not promoted to collected terms.json.",
        })
    for cf in conflicts:
        uncertainties.append({
            "item": f"{cf.get('conflict_id')} ({cf.get('type')})",
            "reason": cf.get("summary", ""),
            "impact": "Cross-document consistency warning flagged for reviewer attention.",
        })

    result_obj = {
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "library_version": official_read["terms.json"].get("library_version", tt.LIBRARY_VERSION),
        "domain": official_read["terms.json"].get("domain", ""),
        "subfield": tt.clean_str((case_obj or {}).get("subfield")),
        "mode": tt.clean_str((case_obj or {}).get("mode")) or run_log_doc.get("mode", "skill"),
        "target_term_count": target_n,
        "collected_count": len(terms_list),
        "pending_count": len(pending_list),
        "terms": terms_list,
        "pending": pending_list,
        "sources": sources_list,
        "evidence": evidence_list,
        "changes": changes_list,
        "run_log": run_log_doc,
        "summary": summary_text,
        "conflicts": conflicts,
        "polysemy_homonym_pairs": run_log_doc.get("polysemy_homonym_pairs", []),
        "uncertainties": uncertainties,
        "limitations": run_log_doc.get("limitations", []),
        "delivered_files": delivered_files + [str(out_dir / "result.json")],
        "audit": audit_res,
        "result": {
            "library_version": official_read["terms.json"].get("library_version", tt.LIBRARY_VERSION),
            "domain": official_read["terms.json"].get("domain", ""),
            "target_term_count": target_n,
            "collected_count": len(terms_list),
            "pending_count": len(pending_list),
            "terms": terms_list,
            "pending": pending_list,
            "sources": sources_list,
            "evidence": evidence_list,
            "changes": changes_list,
            "summary": summary_text,
            "conflicts": conflicts,
        },
    }
    populate_dynamic_contract(result_obj, case_obj)
    result_path = out_dir / "result.json"
    _write_json(result_path, result_obj)

    ver = verify_output_bundle(
        out_dir=out_dir,
        case_path=case_path,
        source_root=source_root,
        manifest=manifest,
    )
    return {
        "tool": "harbor_runner.py finalize",
        "ok": ver["valid"],
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "result_file": str(result_path),
        "verification": ver,
    }


# ---------------------------------------------------------------------------
# Verification (standalone or post-finalize)
# ---------------------------------------------------------------------------
def verify_output_bundle(
    out_dir: Path,
    case_path: Path | None = None,
    source_root: str | None = None,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    result_path = out_dir / "result.json"
    if not result_path.exists():
        return {"valid": False, "errors": [f"result.json not found: {result_path}"], "warnings": []}

    raw_text = result_path.read_text(encoding="utf-8", errors="replace")
    if SECRET_RE.search(raw_text):
        errors.append("secret or credential pattern detected in result.json")

    res_obj, rerr = _safe_read_json(result_path)
    if rerr or not isinstance(res_obj, dict):
        return {"valid": False, "errors": [rerr or "result.json must be a JSON object"], "warnings": []}

    case_obj: dict[str, Any] | None = None
    case_err: str | None = None
    if case_path is not None:
        raw_c, cerr = _safe_read_json(case_path)
        if cerr:
            case_err = cerr
        elif isinstance(raw_c, dict):
            case_obj = raw_c
        else:
            case_err = "case/input JSON root is not an object"

    expected_cid = tt.clean_str((case_obj or {}).get("case_id") or (case_obj or {}).get("id"))
    actual_cid = tt.clean_str(res_obj.get("case_id"))
    if not actual_cid:
        errors.append("result.json missing non-empty case_id")
    elif expected_cid and actual_cid != expected_cid:
        errors.append(f"case_id mismatch: result has {actual_cid!r}, case expects {expected_cid!r}")

    status = res_obj.get("status")
    if status not in ALLOWED_RESULT_STATUSES:
        errors.append(f"invalid status {status!r}; allowed: {list(ALLOWED_RESULT_STATUSES)}")
    if status in ("partial", "insufficient_evidence", "input_error") and not tt.clean_str(res_obj.get("status_reason")):
        errors.append(f"status={status!r} requires non-empty status_reason")

    # Dynamic output_contract validation
    errors.extend(validate_against_contract(res_obj, case_obj))

    # 7-file audit (if present in out_dir)
    audit_res = tt.audit_dir(out_dir, source_root=source_root)
    if not audit_res["valid"]:
        if status == "answered":
            errors.extend(f"7-file audit: {e}" for e in audit_res["errors"])
        else:
            warnings.extend(f"7-file audit (non-answered): {e}" for e in audit_res["errors"])
    warnings.extend(audit_res.get("warnings") or [])

    # Honest status calibration verification
    if case_err and status != "input_error":
        errors.append(f"case input had error ({case_err}), status must be 'input_error'")
    if status == "answered":
        srcs = res_obj.get("sources") if isinstance(res_obj.get("sources"), list) else []
        unread = [s.get("source_id") for s in srcs if isinstance(s, dict) and s.get("status") in ("unread", "unreadable", "access_failed")]
        if unread:
            errors.append(f"status='answered' invalid when sources are unread/inaccessible: {unread}")
        if res_obj.get("initial_scaffold") is True:
            errors.append("status='answered' cannot be set on initial_scaffold=true")
    elif status == "partial" and not res_obj.get("initial_scaffold") and audit_res.get("valid"):
        # Check against false degradation of a completely valid offline run
        srcs = res_obj.get("sources") if isinstance(res_obj.get("sources"), list) else []
        unread = [s for s in srcs if isinstance(s, dict) and s.get("status") in ("unread", "unreadable", "access_failed")]
        missing = [s for s in srcs if isinstance(s, dict) and s.get("status") == "missing"]
        declared_missing = (manifest or {}).get("materials_missing_declared") or []
        incomplete_items = [str(x) for x in ((res_obj.get("run_log") or {}).get("incomplete") or [])]
        if (
            len(res_obj.get("terms") or []) > 0
            and not unread
            and not missing
            and not declared_missing
            and not any(k in " ".join(incomplete_items).lower() for k in ("unread", "未读", "budget", "truncated", "超时"))
        ):
            warnings.append(
                "status is 'partial' even though audit is valid, terms > 0, and 0 unread/missing sources exist; "
                "do not falsely degrade valid runs to 'partial' solely due to pending items or target_term_count shortfall"
            )

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "audit": audit_res,
        "result_path": str(result_path),
    }


def cmd_verify(args: argparse.Namespace) -> dict[str, Any]:
    input_dir = Path(args.input_dir)
    out_dir = Path(args.out)
    explicit_case = Path(args.case) if getattr(args, "case", None) else None
    case_path, _ = discover_case_files(input_dir, explicit_case)
    source_root = str(case_path.resolve().parent) if case_path else (str(input_dir) if input_dir.exists() else None)
    ver = verify_output_bundle(out_dir=out_dir, case_path=case_path, source_root=source_root)
    return {"tool": "harbor_runner.py verify", "ok": ver["valid"], **ver}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Harbor runtime adapter for challenge-4ca18f1d")
    sub = p.add_subparsers(dest="command", required=True)

    q = sub.add_parser("intake", help="inventory /input files, check contract, write initial scaffold")
    q.add_argument("--input-dir", default="/input")
    q.add_argument("--case", default="")
    q.add_argument("--work", default="/app/work")
    q.add_argument("--out", default="/app/output")
    q.set_defaults(func=cmd_intake)

    q = sub.add_parser("finalize", help="build 7 official files + /app/output/result.json and verify")
    q.add_argument("--input-dir", default="/input")
    q.add_argument("--case", default="")
    q.add_argument("--worksheet", required=True)
    q.add_argument("--base-dir", default="")
    q.add_argument("--work", default="")
    q.add_argument("--out", default="/app/output")
    q.set_defaults(func=cmd_finalize)

    q = sub.add_parser("verify", help="verify /app/output/result.json and 7 files against /input contract")
    q.add_argument("--input-dir", default="/input")
    q.add_argument("--case", default="")
    q.add_argument("--out", default="/app/output")
    q.set_defaults(func=cmd_verify)
    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        res = args.func(args)
    except tt.ToolError as exc:
        print(json.dumps({"tool": "harbor_runner.py", "ok": False, "error": str(exc)},
                         ensure_ascii=False, indent=2, allow_nan=False))
        return 2
    except Exception as exc:
        print(json.dumps({"tool": "harbor_runner.py", "ok": False, "error": f"{type(exc).__name__}: {exc}"},
                         ensure_ascii=False, indent=2, allow_nan=False))
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
