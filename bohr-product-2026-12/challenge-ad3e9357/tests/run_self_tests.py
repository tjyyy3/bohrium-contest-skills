#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本包自测：公开示例 + 对抗夹具（离线，仅标准库）。

用法:
  python -B tests/run_self_tests.py
退出码: 0 全部通过; 1 存在失败。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "patent_search.py"
VALIDATOR = ROOT / "scripts" / "validate_output.py"
EXAMPLE = ROOT / "examples" / "case-example.json"

RESULTS = []


def base_record(rid="rec-1", num="US 10,123,456 B2"):
    return {
        "record_id": rid, "record_type": "grant", "publication_number": num,
        "application_number": "US 15/123,456", "priority_numbers": ["US 62/100,001"],
        "family_id": "FAM-1", "title": "Solid electrolyte with lithium dendrite suppression",
        "abstract": "A solid electrolyte that suppresses lithium dendrite growth.",
        "assignee": "Example Energy Inc.", "ipc": ["H01M 10/0562"],
        "publication_date": "2019-05-14", "filing_date": "2016-11-03",
        "claims": [{"claim_number": 1, "text": "A solid electrolyte for suppressing lithium dendrites."}],
        "legal_status": "granted", "status_date": "2022-01-10", "status_source": "USPTO snapshot",
        "access_status": "ok", "source": "USPTO bulk snapshot (example)",
    }


def case_with(records, queries, contract=None, **extra):
    c = {"case_id": "fixture-001", "records": records, "queries": queries}
    if contract is not None:
        c["output_contract"] = contract
    else:
        c["output_contract"] = {"result": "检索结果", "evidence": "证据记录", "status": "状态说明"}
    c.update(extra)
    return c


def run_tool(sub, case_path, out_dir, extra_args=()):
    cmd = [sys.executable, "-B", "-X", "utf8", str(TOOL), sub, "--input", str(case_path)]
    if sub == "inspect":
        cmd += ["--out", str(out_dir / "inspect.json")]
    if sub == "search":
        cmd += ["--outdir", str(out_dir)]
    cmd += list(extra_args)
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p


def run_validate(result_path, input_path=None, strict=True, input_dir=None):
    cmd = [sys.executable, "-B", "-X", "utf8", str(VALIDATOR), "--result", str(result_path)]
    if input_path is not None:
        cmd += ["--input", str(input_path)]
    if input_dir is not None:
        cmd += ["--input-dir", str(input_dir)]
    if strict:
        cmd += ["--strict"]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        rep = json.loads(p.stdout)
    except Exception:  # noqa: BLE001
        rep = {"valid": False, "errors": ["validator_output_not_json: " + (p.stdout + p.stderr)[:200]], "warnings": []}
    return p.returncode, rep, p


def check(name, cond, detail="", failures=None):
    if failures is None:
        failures = []
    if not cond:
        failures.append("%s: %s" % (name, detail))
    return failures


def t1_public_example(tmp):
    f = []
    outdir = tmp / "t1"
    p = run_tool("search", EXAMPLE, outdir)
    check("exit", p.returncode == 0, "rc=%s stderr=%s" % (p.returncode, p.stderr[-300:]), f)
    check("no_traceback", "Traceback" not in (p.stderr or ""), p.stderr[-200:], f)
    res_path = outdir / "result.json"
    check("result_exists", res_path.exists(), "missing result.json", f)
    if not res_path.exists():
        return f
    r = json.loads(res_path.read_text(encoding="utf-8"))
    check("status_answered", r.get("status") == "answered", str(r.get("status")), f)
    check("unbound_empty", r.get("output_contract_unbound") == [], str(r.get("output_contract_unbound")), f)
    check("candidates", sorted(c["record_id"] for c in r["candidates"]) == ["rec-1", "rec-3"],
          str([c["record_id"] for c in r["candidates"]]), f)
    check("families_f1", any(fx["family_id"] == "F1" and sorted(fx["members"]) == ["rec-1", "rec-2"]
                             for fx in r["families"]), str(r["families"]), f)
    nums = [q for q in r["queries"] if q["query_type"] == "number"]
    check("number_hit", nums and nums[0]["count"] == 1 and nums[0]["hits"][0]["record_id"] == "rec-1",
          str(nums), f)
    check("contract_fields", all(k in r for k in ("result", "evidence", "status")),
          str(r.get("output_contract_fields")), f)
    rc, rep, pv = run_validate(res_path, EXAMPLE)
    check("validate", rc == 0 and rep.get("valid") is True, json.dumps(rep, ensure_ascii=False)[:400], f)
    for key in ("result", "sources", "uncertainties", "change_records", "gaps", "queries", "legal_status_checks"):
        check("top_" + key, key in r, "missing " + key, f)
    return f


def t2_number_variants(tmp):
    f = []
    sys.path.insert(0, str(ROOT / "scripts"))
    import patent_search as ps
    rec_variants = ps.normalize_patent_number("US 10,123,456 B2")["variants"]
    for q in ("US-10123456-B2", "US10123456B2", "10123456", "US 10,123,456", "us10123456b2", "专利号：US 10 123 456 B2"):
        qv = set(ps.normalize_patent_number(q)["variants"])
        check("overlap_%s" % q, bool(qv & set(rec_variants)),
              "query variants=%s record variants=%s" % (sorted(qv), rec_variants), f)
    case = case_with([base_record()], ["US-10123456-B2", "US10123456B2", "10123456", "US 10,123,456",
                                       "us10123456b2", "专利号：US 10 123 456 B2"])
    cp = tmp / "t2.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t2"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, "rc=%s %s" % (p.returncode, p.stderr[-200:]), f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    for q in r["queries"]:
        check("hit_%s" % q["query"], q["query_type"] == "number" and q["count"] == 1
              and q["hits"][0]["record_id"] == "rec-1", json.dumps(q, ensure_ascii=False)[:200], f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:300], f)
    return f


def t3_family_conflict(tmp):
    f = []
    r1 = base_record()
    r2 = base_record(rid="rec-2", num="US 15/123,456")
    r2["record_type"] = "application"
    r2["legal_status"] = "expired"
    r2["status_date"] = "2024-01-01"
    case = case_with([r1, r2], ["solid electrolyte"], contract={"result": "r", "status": "s"})
    cp = tmp / "t3.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t3"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    kinds = [u["kind"] for u in r["uncertainties"]]
    check("partial", r["status"] == "partial", r["status"], f)
    check("conflict", "legal_status_conflict" in kinds, str(kinds), f)
    check("checks2", len(r["legal_status_checks"]) == 2, str(r["legal_status_checks"]), f)
    fam = [fx for fx in r["families"] if sorted(fx["members"]) == ["rec-1", "rec-2"]]
    check("same_family", bool(fam), str(r["families"]), f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t4_blocked_access(tmp):
    f = []
    r_ok = base_record()
    r_bad = base_record(rid="rec-2", num="EP 1234567 A1")
    r_bad["family_id"] = "FAM-2"
    r_bad["access_status"] = "restricted"
    r_bad["legal_status"] = "pending"
    case = case_with([r_ok, r_bad], ["solid electrolyte lithium dendrite"])
    cp = tmp / "t4.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t4"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("blocked_not_candidate", all(c["record_id"] != "rec-2" for c in r["candidates"]),
          str([c["record_id"] for c in r["candidates"]]), f)
    check("gap_access", any(g["kind"] == "source_access_limited" for g in r["gaps"]),
          str([g["kind"] for g in r["gaps"]]), f)
    check("partial", r["status"] == "partial", r["status"], f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t5_legal_missing(tmp):
    f = []
    r1 = base_record()
    r1["legal_status"] = ""
    r1.pop("status_date", None)
    r1.pop("status_source", None)
    case = case_with([r1], ["solid electrolyte"])
    cp = tmp / "t5.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t5"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("gap_legal", any(g["kind"] == "legal_status_unknown" for g in r["gaps"]),
          str([g["kind"] for g in r["gaps"]]), f)
    check("no_legal_check", r["legal_status_checks"] == [], str(r["legal_status_checks"]), f)
    check("partial", r["status"] == "partial", r["status"], f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t6_contract_dict_unknown(tmp):
    f = []
    case = case_with([base_record()], ["solid electrolyte"],
                     contract={"result": "检索结果", "citation_network": "引用网络"})
    cp = tmp / "t6.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t6"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("unbound", r.get("output_contract_unbound") == ["citation_network"],
          str(r.get("output_contract_unbound")), f)
    check("null_field", "citation_network" in r and r["citation_network"] is None, "missing/null", f)
    check("partial", r["status"] == "partial", r["status"], f)
    check("unc", any(u["kind"] == "output_contract_field_unbound" for u in r["uncertainties"]),
          str([u["kind"] for u in r["uncertainties"]]), f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t7_contract_list(tmp):
    f = []
    case = case_with([base_record()], ["solid electrolyte"],
                     contract=["result", "evidence", "status"])
    cp = tmp / "t7.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t7"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("fields", all(k in r and r[k] is not None for k in ("result", "evidence", "status")),
          str(r.get("output_contract_fields")), f)
    check("unbound_empty", r.get("output_contract_unbound") == [], str(r.get("output_contract_unbound")), f)
    check("answered", r["status"] == "answered", r["status"], f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t8_contract_text(tmp):
    f = []
    case = case_with([base_record()], ["solid electrolyte"],
                     contract="需要输出：检索结果、证据、状态说明")
    cp = tmp / "t8.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t8"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("unbound_nonempty", len(r.get("output_contract_unbound", [])) >= 1,
          str(r.get("output_contract_unbound")), f)
    for fld in r.get("output_contract_unbound", []):
        check("null_" + fld, fld in r and r[fld] is None, "field not null", f)
    check("partial", r["status"] == "partial", r["status"], f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t9_no_records_no_contract(tmp):
    f = []
    case = {"case_id": "fixture-empty", "queries": ["solid electrolyte"]}
    cp = tmp / "t9.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t9"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("insufficient", r["status"] == "insufficient_evidence", r["status"], f)
    check("gap_records", any(g["kind"] == "no_corpus_records" for g in r["gaps"]),
          str([g["kind"] for g in r["gaps"]]), f)
    check("warn_contract", any(w.startswith("output_contract_not_found") for w in r.get("warnings", [])),
          str(r.get("warnings")), f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t10_invalid_json(tmp):
    f = []
    cp = tmp / "t10.json"
    cp.write_text("{not json", encoding="utf-8")
    out = tmp / "t10"
    p = run_tool("search", cp, out)
    check("exit2", p.returncode == 2, "rc=%s" % p.returncode, f)
    check("no_traceback", "Traceback" not in (p.stderr or ""), p.stderr[-200:], f)
    rp = out / "result.json"
    check("result_written", rp.exists(), "missing result.json", f)
    if rp.exists():
        r = json.loads(rp.read_text(encoding="utf-8"))
        check("input_error", r["status"] == "input_error", r["status"], f)
        check("required_keys", all(k in r for k in ("case_id", "status", "result", "sources", "gaps")), "keys", f)
        rc, rep, _ = run_validate(rp)
        check("validate_structural", rc == 0 and rep.get("valid") is True, str(rep)[:300], f)
        rc2, rep2, _ = run_validate(rp, cp)
        check("validate_with_bad_input", rc2 == 0 and rep2.get("valid") is True,
              "input_error 结果只需结构校验: " + str(rep2)[:300], f)
    q = run_tool("inspect", cp, out)
    check("inspect_exit2", q.returncode == 2 and "Traceback" not in (q.stderr or ""), "rc=%s" % q.returncode, f)
    return f


def t11_top_level_list(tmp):
    f = []
    cp = tmp / "t11.json"
    cp.write_text("[1, 2, 3]", encoding="utf-8")
    out = tmp / "t11"
    p = run_tool("search", cp, out)
    check("exit2", p.returncode == 2, "rc=%s" % p.returncode, f)
    check("no_traceback", "Traceback" not in (p.stderr or ""), p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("input_error", r["status"] == "input_error", r["status"], f)
    check("errors_present", isinstance(r.get("errors"), list) and r["errors"], str(r.get("errors")), f)
    rc, rep, _ = run_validate(out / "result.json")
    check("validate_structural", rc == 0 and rep.get("valid") is True, str(rep)[:300], f)
    return f


def t12_duplicate_record_ids(tmp):
    f = []
    r1 = base_record()
    r2 = base_record()
    r2["publication_number"] = "EP 7654321 B1"
    r2["family_id"] = "FAM-2"
    r2["title"] = "Solid electrolyte second record"
    case = case_with([r1, r2], ["solid electrolyte"])
    cp = tmp / "t12.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t12"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    ids = sorted(c["record_id"] for c in r["candidates"])
    check("ids_unique", len(ids) == len(set(ids)) and "rec-1" in ids and any(i.startswith("rec-1_") for i in ids),
          str(ids), f)
    check("warn_rename", any(w.startswith("duplicate_record_id_renamed") for w in r.get("warnings", [])),
          str(r.get("warnings")), f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t13_cjk_query(tmp):
    f = []
    r1 = base_record()
    r1["title"] = "固态电解质抑制锂枝晶的界面层"
    r1["abstract"] = "本发明提供一种固态电解质，可抑制锂枝晶生长。"
    case = case_with([r1], ["固态电解质 锂枝晶"])
    cp = tmp / "t13.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t13"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("hit", any(c["record_id"] == "rec-1" for c in r["candidates"]), str(r["candidates"])[:200], f)
    c = [c for c in r["candidates"] if c["record_id"] == "rec-1"]
    check("evidence_quote", c and any(e.get("quote") for e in c[0]["evidence"]), str(c)[:200], f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t14_filters_apply_to_number(tmp):
    f = []
    r_old = base_record()
    r_old["publication_date"] = "2015-01-01"
    r_new = base_record(rid="rec-2", num="US 11,000,000 B2")
    r_new["family_id"] = "FAM-2"
    r_new["publication_date"] = "2021-01-01"
    case = case_with([r_old, r_new], ["US 10,123,456 B2", "US 11,000,000 B2", "solid electrolyte"],
                     filters={"date_from": "2018-01-01"})
    cp = tmp / "t14.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t14"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    qs = {q["query"]: q for q in r["queries"]}
    check("old_number_filtered", qs["US 10,123,456 B2"]["count"] == 0, str(qs["US 10,123,456 B2"])[:200], f)
    check("new_number_hit", qs["US 11,000,000 B2"]["count"] == 1, str(qs["US 11,000,000 B2"])[:200], f)
    check("old_not_candidate", all(c["record_id"] != "rec-1" for c in r["candidates"]),
          str([c["record_id"] for c in r["candidates"]]), f)
    check("partial", r["status"] == "partial", r["status"], f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t15_material_file(tmp):
    f = []
    mat = tmp
    (mat / "patents.json").write_text(json.dumps({"patents": [base_record()]}, ensure_ascii=False), encoding="utf-8")
    (mat / "notes.md").write_text("Title: Solid electrolyte note\nNumber: US 9,000,000 B2\nAbstract: lithium dendrite suppression solid electrolyte\n",
                                  encoding="utf-8")
    case = {"case_id": "fixture-material", "queries": ["US 10,123,456 B2", "lithium dendrite"],
            "materials": ["patents.json", "notes.md", "missing.json"],
            "output_contract": {"result": "r", "status": "s"}}
    cp = tmp / "t15.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t15"
    p = run_tool("search", cp, out, ["--input-dir", str(tmp)])
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("gap_missing", any(g["kind"] == "material_missing" for g in r["gaps"]),
          str([g["kind"] for g in r["gaps"]]), f)
    check("sources", any(s.get("kind") in ("json", "corpus") for s in r["sources"]), str(r["sources"])[:300], f)
    ids = sorted(m for x in r["families"] for m in x["members"])
    check("has_note_record", any(x.startswith("rec_") for x in ids) or len(ids) >= 2, str(ids), f)
    check("partial", r["status"] == "partial", r["status"], f)
    rc, rep, _ = run_validate(out / "result.json", cp, input_dir=tmp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t16_answer_empty_no_gaps_impossible(tmp):
    """若没有查询则不得假装 answered。"""
    f = []
    case = case_with([base_record()], [])
    cp = tmp / "t16.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t16"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-200:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("not_answered", r["status"] != "answered", r["status"], f)
    check("warning_query", any("query" in w for w in r.get("warnings", [])), str(r.get("warnings")), f)
    rc, rep, _ = run_validate(out / "result.json", cp, strict=False)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def write_minimal_pdf(path, lines):
    """生成临时、自造的单页 PDF；不使用任何正式案例内容。"""
    def esc(line):
        return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    commands = ["BT", "/F1 12 Tf", "72 740 Td"]
    for line in lines:
        commands.extend(["(%s) Tj" % esc(line), "0 -20 Td"])
    commands.append("ET")
    stream = ("\n".join(commands) + "\n").encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
    ]
    payload = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(payload))
        payload.extend(("%d 0 obj\n" % i).encode("ascii"))
        payload.extend(obj)
        payload.extend(b"\nendobj\n")
    xref = len(payload)
    payload.extend(("xref\n0 %d\n" % (len(objects) + 1)).encode("ascii"))
    payload.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        payload.extend(("%010d 00000 n \n" % offset).encode("ascii"))
    payload.extend(("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref)).encode("ascii"))
    path.write_bytes(bytes(payload))


def t17_pdf_text_layer(tmp):
    f = []
    pdf = tmp / "text.pdf"
    write_minimal_pdf(pdf, [
        "Title: Unrelated ceramics note",
        "Number: EP 7654321 B1",
        "Abstract: A ceramic sintering process unrelated to the query.",
        "---",
        "Title: Solid electrolyte with lithium dendrite suppression",
        "Number: US 10,123,456 B2",
        "Abstract: A solid electrolyte suppresses lithium dendrite growth.",
    ])
    case = {"case_id": "fixture-pdf-text", "queries": ["US 10,123,456 B2", "lithium dendrite"],
            "materials": ["text.pdf"], "output_contract": {"result": "r", "status": "s"}}
    cp = tmp / "t17.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t17"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-300:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    source = next(s for s in r["sources"] if s.get("material_id") == "text.pdf")
    check("not_generic", source.get("parse_method") != "generic", str(source), f)
    if source.get("parse_method") == "unavailable":
        check("parser_gap", any(g["kind"] == "pdf_parser_unavailable" for g in r["gaps"]),
              str(r["gaps"]), f)
        check("no_fake_records", not r["candidates"] and source.get("records") == 0, str(r["candidates"]), f)
    else:
        check("one_pdf_record", len(r["candidates"]) == 1, str(r["candidates"])[:300], f)
        check("number_and_topic_hit", all(q["count"] == 1 for q in r["queries"]), str(r["queries"])[:300], f)
        if r["candidates"]:
            cand = r["candidates"][0]
            loc = cand.get("source_location", {})
            check("candidate_page_source", loc.get("material_id") == "text.pdf" and loc.get("page") == 1,
                  str(loc), f)
            check("number_evidence", any(e.get("field") == "text" and "10,123,456" in e.get("quote", "")
                                         for e in cand["evidence"]), str(cand["evidence"]), f)
            sys.path.insert(0, str(ROOT / "scripts"))
            import patent_search as ps
            loaded = ps.load_case(cp, tmp)
            rec = next(x for x in loaded["records"] if x["record_id"] == cand["record_id"])
            check("second_block_has_page_base", rec["source_location"]["char_start"] > 0,
                  str(rec["source_location"]), f)
            pages, _, _ = ps._extract_pdf_pages(pdf, pdf.read_bytes())
            page_text = pages[0]["text"]
            for ev in cand["evidence"]:
                sl = ev.get("source_location")
                check("evidence_source_present", isinstance(sl, dict), str(ev), f)
                if isinstance(sl, dict):
                    check("evidence_page_offsets", sl.get("page") == 1 and
                          page_text[sl["char_start"]:sl["char_end"]] == ev["quote"], str(ev), f)
    check("no_container_bytes", "%PDF" not in json.dumps(r, ensure_ascii=False), "PDF header leaked", f)
    rc, rep, _ = run_validate(out / "result.json", cp, input_dir=tmp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:500], f)
    return f


def t19_ipc_cpc_and_topic_with_years(tmp):
    """验证含年份/单位的主题检索不被误判为专利号、IPC/CPC 规范化匹配及 US 逗号优先权号不被拆分。"""
    f = []
    r1 = base_record()
    r1["cpc"] = ["Y02E 60/10"]
    case = case_with(
        [r1],
        ["Dendrite suppression 2020", "In situ 2021", "H01M10/0562", "CPC: Y02E 60/10"],
        filters={"ipc_prefix": "H01M10/05"},
    )
    cp = tmp / "t19.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t19"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-300:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    qs = {q["query"]: q for q in r["queries"]}
    check("year_topic_1", qs["Dendrite suppression 2020"]["query_type"] == "topic" and qs["Dendrite suppression 2020"]["count"] == 1,
          str(qs["Dendrite suppression 2020"])[:250], f)
    check("in_situ_topic", qs["In situ 2021"]["query_type"] == "topic", str(qs["In situ 2021"])[:200], f)
    check("ipc_match", qs["H01M10/0562"]["query_type"] == "topic" and qs["H01M10/0562"]["count"] == 1,
          str(qs["H01M10/0562"])[:250], f)
    check("cpc_match", qs["CPC: Y02E 60/10"]["query_type"] == "topic" and qs["CPC: Y02E 60/10"]["count"] == 1,
          str(qs["CPC: Y02E 60/10"])[:250], f)
    fam = r["families"][0]
    check("prio_not_split", "us62100001" in fam["numbers"] and "001" not in fam["numbers"],
          str(fam["numbers"]), f)
    cnt = r["counts"]
    check("counts_sum", cnt["records_total"] == cnt["records_usable"] + cnt["records_blocked"], str(cnt), f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t20_claim_element_mapping(tmp):
    """验证权利要求独立/从属拆解、要素对照绑定与缺权利要求时的诚实记录。"""
    f = []
    r1 = base_record()
    r1["claims"] = [
        {"claim_number": 1, "text": "A solid electrolyte for suppressing lithium dendrites comprising a lithium garnet and a protective interlayer."},
        {"claim_number": 2, "text": "The solid electrolyte of claim 1 wherein the protective interlayer comprises Li3PO4."},
    ]
    r2 = base_record(rid="rec-2", num="EP 7654321 B1")
    r2["family_id"] = "FAM-2"
    r2["application_number"] = "EP 17000001"
    r2["priority_numbers"] = []
    r2["claims"] = []
    r2["title"] = "Solid electrolyte without claims text"
    r2["abstract"] = "Solid electrolyte protective interlayer summary only."
    case = case_with([r1, r2], ["solid electrolyte protective interlayer"],
                     contract=["result", "claim_mapping", "status"])
    cp = tmp / "t20.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t20"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-300:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("contract_bound", isinstance(r.get("claim_mapping"), list) and len(r["claim_mapping"]) >= 2,
          str(r.get("output_contract_unbound")), f)
    cm1 = [m for m in r["claim_mappings"] if m["record_id"] == "rec-1" and m["claim_number"] == "1"]
    cm2 = [m for m in r["claim_mappings"] if m["record_id"] == "rec-1" and m["claim_number"] == "2"]
    check("indep_claim", bool(cm1) and cm1[0]["claim_type"] == "independent" and cm1[0]["depends_on"] == [],
          str(cm1), f)
    check("dep_claim", bool(cm2) and cm2[0]["claim_type"] == "dependent" and cm2[0]["depends_on"] == ["1"],
          str(cm2), f)
    check("missing_claims_unc", any(u["kind"] == "claims_text_missing" and "rec-2" in u.get("record_ids", [])
                                    for u in r["uncertainties"]), str(r["uncertainties"]), f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t21_pdf_uspto_facsimile_style(tmp):
    """验证无 Key:value 前缀的 USPTO 式 PDF 抽取、不吞并正文、号码/权利要求命中与 strict 校验。"""
    f = []
    pdf = tmp / "uspto_facsimile.pdf"
    write_minimal_pdf(pdf, [
        "(10) Patent No.: US 10,123,456 B2",
        "Date of Patent: May 14, 2019",
        "(21) Appl. No.: 15/123,456",
        "Solid electrolyte with lithium dendrite suppression",
        "What is claimed is:",
        "1. A solid electrolyte comprising a garnet layer wherein dendrite growth is suppressed.",
    ])
    case = {"case_id": "fixture-uspto-pdf", "queries": ["US 10,123,456 B2", "garnet dendrite"],
            "materials": ["uspto_facsimile.pdf"], "output_contract": {"result": "r", "status": "s"}}
    cp = tmp / "t21.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t21"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-300:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    source = next(s for s in r["sources"] if s.get("material_id") == "uspto_facsimile.pdf")
    if source.get("parse_method") == "unavailable":
        check("parser_gap", any(g["kind"] == "pdf_parser_unavailable" for g in r["gaps"]), str(r["gaps"]), f)
    else:
        check("both_queries_hit", all(q["count"] == 1 for q in r["queries"]), str(r["queries"])[:300], f)
        check("pub_detected", r["candidates"] and r["candidates"][0]["normalized_number"] == "us10123456b2",
              str(r["candidates"])[:300], f)
        check("title_not_swallowed", r["candidates"] and r["candidates"][0]["title"] == "",
              str(r["candidates"][0].get("title")), f)
        check("claim_mapped_from_text", any(m.get("source_field") == "text" and m.get("claim_number") == "1"
                                            for m in r.get("claim_mappings", [])), str(r.get("claim_mappings")), f)
    rc, rep, _ = run_validate(out / "result.json", cp, input_dir=tmp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t18_pdf_without_text_layer(tmp):
    f = []
    write_minimal_pdf(tmp / "scan.pdf", [])
    case = {"case_id": "fixture-pdf-scan", "queries": ["US 10,123,456 B2"],
            "materials": ["scan.pdf"], "output_contract": {"result": "r", "status": "s"}}
    cp = tmp / "t18.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t18"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-300:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    source = next(s for s in r["sources"] if s.get("material_id") == "scan.pdf")
    check("honest_status", r["status"] == "insufficient_evidence", r["status"], f)
    check("no_candidates", r["candidates"] == [] and source.get("records") == 0, str(r["candidates"]), f)
    check("not_generic", source.get("parse_method") != "generic", str(source), f)
    check("explicit_gap", any(g["kind"] in ("pdf_no_text_layer", "pdf_parser_unavailable", "pdf_parse_error")
                              for g in r["gaps"]), str(r["gaps"]), f)
    check("no_container_bytes", "%PDF" not in json.dumps(r, ensure_ascii=False), "PDF header leaked", f)
    rc, rep, _ = run_validate(out / "result.json", cp, input_dir=tmp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:500], f)
    return f


def t19_ipc_cpc_and_topic_with_years(tmp):
    """验证含年份/单位的主题检索不被误判为专利号、IPC/CPC 规范化匹配及 US 逗号优先权号不被拆分。"""
    f = []
    r1 = base_record()
    r1["cpc"] = ["Y02E 60/10"]
    case = case_with(
        [r1],
        ["Dendrite suppression 2020", "In situ 2021", "H01M10/0562", "CPC: Y02E 60/10"],
        filters={"ipc_prefix": "H01M10/05"},
    )
    cp = tmp / "t19.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t19"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-300:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    qs = {q["query"]: q for q in r["queries"]}
    check("year_topic_1", qs["Dendrite suppression 2020"]["query_type"] == "topic" and qs["Dendrite suppression 2020"]["count"] == 1,
          str(qs["Dendrite suppression 2020"])[:250], f)
    check("in_situ_topic", qs["In situ 2021"]["query_type"] == "topic", str(qs["In situ 2021"])[:200], f)
    check("ipc_match", qs["H01M10/0562"]["query_type"] == "topic" and qs["H01M10/0562"]["count"] == 1,
          str(qs["H01M10/0562"])[:250], f)
    check("cpc_match", qs["CPC: Y02E 60/10"]["query_type"] == "topic" and qs["CPC: Y02E 60/10"]["count"] == 1,
          str(qs["CPC: Y02E 60/10"])[:250], f)
    fam = r["families"][0]
    check("prio_not_split", "us62100001" in fam["numbers"] and "001" not in fam["numbers"],
          str(fam["numbers"]), f)
    cnt = r["counts"]
    check("counts_sum", cnt["records_total"] == cnt["records_usable"] + cnt["records_blocked"], str(cnt), f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t20_claim_element_mapping(tmp):
    """验证权利要求独立/从属拆解、要素对照绑定与缺权利要求时的诚实记录。"""
    f = []
    r1 = base_record()
    r1["claims"] = [
        {"claim_number": 1, "text": "A solid electrolyte for suppressing lithium dendrites comprising a lithium garnet and a protective interlayer."},
        {"claim_number": 2, "text": "The solid electrolyte of claim 1 wherein the protective interlayer comprises Li3PO4."},
    ]
    r2 = base_record(rid="rec-2", num="EP 7654321 B1")
    r2["family_id"] = "FAM-2"
    r2["application_number"] = "EP 17000001"
    r2["priority_numbers"] = []
    r2["claims"] = []
    r2["title"] = "Solid electrolyte without claims text"
    r2["abstract"] = "Solid electrolyte protective interlayer summary only."
    case = case_with([r1, r2], ["solid electrolyte protective interlayer"],
                     contract=["result", "claim_mapping", "status"])
    cp = tmp / "t20.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t20"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-300:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("contract_bound", isinstance(r.get("claim_mapping"), list) and len(r["claim_mapping"]) >= 2,
          str(r.get("output_contract_unbound")), f)
    cm1 = [m for m in r["claim_mappings"] if m["record_id"] == "rec-1" and m["claim_number"] == "1"]
    cm2 = [m for m in r["claim_mappings"] if m["record_id"] == "rec-1" and m["claim_number"] == "2"]
    check("indep_claim", bool(cm1) and cm1[0]["claim_type"] == "independent" and cm1[0]["depends_on"] == [],
          str(cm1), f)
    check("dep_claim", bool(cm2) and cm2[0]["claim_type"] == "dependent" and cm2[0]["depends_on"] == ["1"],
          str(cm2), f)
    check("missing_claims_unc", any(u["kind"] == "claims_text_missing" and "rec-2" in u.get("record_ids", [])
                                    for u in r["uncertainties"]), str(r["uncertainties"]), f)
    rc, rep, _ = run_validate(out / "result.json", cp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def t21_pdf_uspto_facsimile_style(tmp):
    """验证无 Key:value 前缀的 USPTO 式 PDF 抽取、不吞并正文、号码/权利要求命中与 strict 校验。"""
    f = []
    pdf = tmp / "uspto_facsimile.pdf"
    write_minimal_pdf(pdf, [
        "(10) Patent No.: US 10,123,456 B2",
        "Date of Patent: May 14, 2019",
        "(21) Appl. No.: 15/123,456",
        "Solid electrolyte with lithium dendrite suppression",
        "What is claimed is:",
        "1. A solid electrolyte comprising a garnet layer wherein dendrite growth is suppressed.",
    ])
    case = {"case_id": "fixture-uspto-pdf", "queries": ["US 10,123,456 B2", "garnet dendrite"],
            "materials": ["uspto_facsimile.pdf"], "output_contract": {"result": "r", "status": "s"}}
    cp = tmp / "t21.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp / "t21"
    p = run_tool("search", cp, out)
    check("exit", p.returncode == 0, p.stderr[-300:], f)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    source = next(s for s in r["sources"] if s.get("material_id") == "uspto_facsimile.pdf")
    if source.get("parse_method") == "unavailable":
        check("parser_gap", any(g["kind"] == "pdf_parser_unavailable" for g in r["gaps"]), str(r["gaps"]), f)
    else:
        check("both_queries_hit", all(q["count"] == 1 for q in r["queries"]), str(r["queries"])[:300], f)
        check("pub_detected", r["candidates"] and r["candidates"][0]["normalized_number"] == "us10123456b2",
              str(r["candidates"])[:300], f)
        check("title_not_swallowed", r["candidates"] and r["candidates"][0]["title"] == "",
              str(r["candidates"][0].get("title")), f)
        check("claim_mapped_from_text", any(m.get("source_field") == "text" and m.get("claim_number") == "1"
                                            for m in r.get("claim_mappings", [])), str(r.get("claim_mappings")), f)
    rc, rep, _ = run_validate(out / "result.json", cp, input_dir=tmp)
    check("validate", rc == 0 and rep.get("valid") is True, str(rep)[:400], f)
    return f


def main():
    tmp_root = Path(tempfile.mkdtemp(prefix="ad3e9357_selftest_"))
    tests = [
        ("T1 public example", t1_public_example),
        ("T2 number variants", t2_number_variants),
        ("T3 family legal conflict", t3_family_conflict),
        ("T4 blocked access", t4_blocked_access),
        ("T5 legal status missing", t5_legal_missing),
        ("T6 contract dict + unmapped field", t6_contract_dict_unknown),
        ("T7 contract list", t7_contract_list),
        ("T8 contract text", t8_contract_text),
        ("T9 no records/no contract", t9_no_records_no_contract),
        ("T10 invalid JSON", t10_invalid_json),
        ("T11 top-level list", t11_top_level_list),
        ("T12 duplicate record ids", t12_duplicate_record_ids),
        ("T13 CJK query", t13_cjk_query),
        ("T14 filters on number query", t14_filters_apply_to_number),
        ("T15 material files + missing", t15_material_file),
        ("T16 no queries not answered", t16_answer_empty_no_gaps_impossible),
        ("T17 PDF text layer + source offsets", t17_pdf_text_layer),
        ("T18 PDF without text layer", t18_pdf_without_text_layer),
        ("T19 IPC/CPC + year topic + US comma prio", t19_ipc_cpc_and_topic_with_years),
        ("T20 claim-element mapping + missing claims", t20_claim_element_mapping),
        ("T21 USPTO-style PDF + claims in text", t21_pdf_uspto_facsimile_style),
    ]
    passed = failed = 0
    try:
        for name, fn in tests:
            sub = tmp_root / ("case_" + name.split()[0])
            sub.mkdir()
            try:
                fails = fn(sub)
            except Exception as exc:  # noqa: BLE001
                fails = ["exception: %s: %s" % (type(exc).__name__, str(exc)[:200])]
            RESULTS.append((name, fails))
            if fails:
                failed += 1
                print("FAIL %-34s %s" % (name, " | ".join(fails[:4])))
            else:
                passed += 1
                print("PASS %-34s" % name)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    print("SUMMARY passed=%d failed=%d total=%d" % (passed, failed, passed + failed))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
