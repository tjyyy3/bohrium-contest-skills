#!/usr/bin/env python3
"""run_self_tests.py — challenge-1e85736f 本地自测（公开示例 + 对抗夹具，20 组）。

用法：python -B tests/run_self_tests.py
仅使用 Python 标准库；所有夹具写入系统临时目录，不联网。
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
TOOL = SCRIPTS / "lit_track.py"
VALIDATOR = SCRIPTS / "validate_output.py"
sys.path.insert(0, str(SCRIPTS))
import validate_output  # noqa: E402

RESULTS = []


def need(fails, cond, msg):
    if not cond:
        fails.append(msg)
    return bool(cond)


def run_tool(case_path, tmp, name="out"):
    outdir = Path(tmp) / name
    proc = subprocess.run([sys.executable, "-B", str(TOOL), "track", "--input", str(case_path),
                           "--outdir", str(outdir), "--quiet"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=180)
    result = None
    rp = outdir / "result.json"
    if rp.exists():
        try:
            result = json.loads(rp.read_text(encoding="utf-8"))
        except Exception:
            result = None
    return proc.returncode, result, outdir, proc.stderr


def validate(res, case):
    return validate_output.validate_result(res, case=case, strict=True)


def base_window(since="2026-01-01T00:00:00+00:00", until="2026-02-01T00:00:00+00:00",
                tz="+00:00"):
    return {"since": since, "until": until, "timezone": tz}


def simple_case(records, **extra):
    case = {
        "case_id": extra.pop("case_id", "case-test"),
        "subscription": extra.pop("subscription", {"topic": "study"}),
        "window": extra.pop("window", base_window()),
        "records": records,
        "output_contract": extra.pop("output_contract", {"notifications": "提醒",
                                                         "new_findings": "新增"}),
    }
    case.update(extra)
    return case


def rec(rid, title, date="2026-01-10", doi=None, arxiv=None, **kw):
    r = {"record_id": rid, "title": title, "publication_date": date,
         "type": kw.pop("type", "journal-article"), "source": kw.pop("source", "crossref")}
    if doi:
        r["doi"] = doi
    if arxiv:
        r["arxiv"] = arxiv
    r.update(kw)
    return r


def test_01_public_example(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t01-")
    case = json.loads((ROOT / "examples" / "case-example.json").read_text(encoding="utf-8"))
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, outdir, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} stderr={err[:200]}")
    if not need(fails, isinstance(res, dict), "无 result.json"):
        return
    need(fails, res["status"] == "answered", f"status={res['status']}")
    c = res["counts"]
    for k, v in {"records_total": 7, "records_in_window": 6, "chains_total": 5,
                 "new_findings": 2, "version_updates": 0, "retractions": 1,
                 "notifications": 3, "duplicate_records": 1, "late_indexed_old": 1,
                 "suppressed": 3, "not_relevant": 1}.items():
        need(fails, c.get(k) == v, f"counts.{k}={c.get(k)} != {v}")
    kinds = [n["kind"] for n in res["result"]["notifications"]]
    need(fails, kinds == ["retraction", "new_finding", "new_finding"],
         f"notifications kinds={kinds}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_02_dedupe_normalization(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t02-")
    case = simple_case([
        rec("a", "Study of catalysts", doi="https://doi.org/10.5555/ABC.1"),
        rec("b", "Study of catalysts", date="2026-01-11", doi="DOI:10.5555/abc.1",
            source="openalex"),
        rec("c", "Study of solid catalysts", date="2026-01-12", arxiv="arXiv:2602.00001v2",
            type="preprint", source="arxiv"),
        rec("d", "Study of solid catalysts", date="2026-01-13", arxiv="2602.00001",
            type="preprint", source="openalex"),
    ])
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["chains_total"] == 2, f"chains={c['chains_total']}")
    need(fails, c["new_findings"] == 2, f"new={c['new_findings']}")
    need(fails, c["duplicate_records"] == 2, f"dups={c['duplicate_records']}")
    need(fails, c["notifications"] == 2, f"notif={c['notifications']}")
    chain_keys = [ch["chain_id"] for ch in res["result"]["chains"]]
    need(fails, "doi:10.5555/abc.1" in chain_keys, f"chain keys={chain_keys}")
    need(fails, "arxiv:2602.00001" in chain_keys, f"chain keys={chain_keys}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_03_window_boundary_timezone(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t03-")
    case = simple_case([
        rec("b1", "Study boundary start", date="2026-01-30T16:00:00Z"),
        rec("b2", "Study before end", date="2026-01-31T15:59:59Z"),
        rec("b3", "Study at end", date="2026-01-31T16:00:00Z"),
        rec("b4", "Study local date", date="2026-01-31"),
    ], window=base_window("2026-01-31T00:00:00+08:00", "2026-02-01T00:00:00+08:00", "+08:00"))
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["records_in_window"] == 3, f"in_window={c['records_in_window']}")
    need(fails, c["new_findings"] == 3, f"new={c['new_findings']}")
    need(fails, c["notifications"] == 3, f"notif={c['notifications']}")
    need(fails, any(s["reason"] == "after_window" for s in res["result"]["suppressed"]),
         "缺少 after_window 抑制")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_04_late_indexed_old(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t04-")
    case = simple_case([
        rec("old", "Study old article", date="2019-05-02", doi="10.5555/old.1",
            indexed_date="2026-01-15"),
    ])
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["late_indexed_old"] == 1, f"late={c['late_indexed_old']}")
    need(fails, c["new_findings"] == 0, f"new={c['new_findings']}")
    need(fails, c["notifications"] == 0, f"notif={c['notifications']}")
    need(fails, res["status"] == "answered", f"status={res['status']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_05_missing_date_and_year_precision(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t05-")
    case = simple_case([
        {"record_id": "m1", "title": "Study missing date", "type": "journal-article",
         "source": "crossref", "doi": "10.5555/m.1"},
        {"record_id": "m2", "title": "Study year only", "publication_date": "2024",
         "type": "journal-article", "source": "crossref", "doi": "10.5555/m.2"},
    ])
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["new_findings"] == 0, f"new={c['new_findings']}")
    need(fails, c["missing_date"] == 1, f"missing_date={c['missing_date']}")
    codes = {g["code"] for g in res["gaps"]}
    need(fails, "missing_date" in codes, f"gaps={codes}")
    need(fails, "date_precision_insufficient" in codes, f"gaps={codes}")
    reasons = {s["reason"] for s in res["result"]["suppressed"]}
    need(fails, "missing_date" in reasons, f"suppressed={reasons}")
    need(fails, "date_precision_insufficient" in reasons, f"suppressed={reasons}")
    need(fails, res["status"] == "partial", f"status={res['status']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_06_after_window(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t06-")
    case = simple_case([rec("fut", "Study future", date="2026-03-01")])
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["new_findings"] == 0 and c["notifications"] == 0,
         f"new={c['new_findings']} notif={c['notifications']}")
    need(fails, any(s["reason"] == "after_window" for s in res["result"]["suppressed"]),
         "缺少 after_window")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_07_timezone_defaulted(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t07-")
    case = simple_case([rec("tz", "Study timezone", date="2026-01-05")],
                       window={"since": "2026-01-01T00:00:00", "until": "2026-02-01T00:00:00"})
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    codes = {u["code"] for u in res["uncertainties"]}
    need(fails, "timezone_defaulted_utc" in codes, f"uncertainties={codes}")
    need(fails, res["counts"]["new_findings"] == 1, f"new={res['counts']['new_findings']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_08_retraction_and_correction(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t08-")
    case = simple_case([
        rec("retr", "Retraction of Study known", date="2026-01-15", doi="10.1111/retr.2",
            type="retraction", relations={"retracts": "10.1111/known.1"}),
        rec("corr", "Correction to Study far", date="2026-01-16", doi="10.1111/corr.3",
            type="correction"),
    ], previous_snapshot={"entries": [
        {"key": "doi:10.1111/known.1", "version": "published", "date": "2025-12-01"}]})
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["retractions"] == 1, f"retractions={c['retractions']}")
    need(fails, c["corrections"] == 1, f"corrections={c['corrections']}")
    kinds = [n["kind"] for n in res["result"]["notifications"]]
    need(fails, kinds == ["retraction", "correction"], f"kinds={kinds}")
    codes = {u["code"] for u in res["uncertainties"]}
    need(fails, "correction_target_unknown" in codes, f"uncertainties={codes}")
    need(fails, res["status"] == "partial", f"status={res['status']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_09_alert_rules_limit_and_disable(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t09-")
    case = simple_case([
        rec("retr", "Retraction of Study A", date="2026-01-20", doi="10.7777/r.1",
            type="retraction", relations={"retracts": "10.7777/unknown.9"}),
        rec("corr", "Correction to Study B", date="2026-01-19", doi="10.7777/c.1",
            type="correction"),
        rec("n1", "Study new one", date="2026-01-11", doi="10.7777/n.1"),
        rec("n2", "Study new two", date="2026-01-12", doi="10.7777/n.2"),
        rec("v1", "Study version", date="2026-01-13", doi="10.7777/v.1"),
    ], previous_snapshot={"entries": [
        {"key": "doi:10.7777/v.1", "version": "preprint", "date": "2025-12-01"}]},
        subscription={"topic": "study", "alerts": {"max_per_window": 2,
                                                   "include_version_updates": False}})
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["new_findings"] == 2, f"new={c['new_findings']}")
    need(fails, c["version_updates"] == 1, f"upd={c['version_updates']}")
    need(fails, c["notifications"] == 2, f"notif={c['notifications']}")
    kinds = [n["kind"] for n in res["result"]["notifications"]]
    need(fails, kinds == ["retraction", "correction"], f"kinds={kinds}")
    reasons = [s["reason"] for s in res["result"]["suppressed"]]
    need(fails, reasons.count("alert_limit") == 2, f"reasons={reasons}")
    need(fails, "version_update_disabled" in reasons, f"reasons={reasons}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_10_idempotent_snapshot_chaining(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t10-")
    case = json.loads((ROOT / "examples" / "case-example.json").read_text(encoding="utf-8"))
    cp = Path(tmp) / "case1.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc1, res1, _o, err1 = run_tool(cp, tmp, "out1")
    need(fails, rc1 == 0 and isinstance(res1, dict), f"run1 rc={rc1} {err1[:200]}")
    if not isinstance(res1, dict):
        return
    case2 = copy.deepcopy(case)
    case2["case_id"] = "example-track-001-run2"
    case2["previous_snapshot"] = res1["result"]["next_snapshot"]
    cp2 = Path(tmp) / "case2.json"
    cp2.write_text(json.dumps(case2, ensure_ascii=False), encoding="utf-8")
    rc2, res2, _o2, err2 = run_tool(cp2, tmp, "out2")
    need(fails, rc2 == 0 and isinstance(res2, dict), f"run2 rc={rc2} {err2[:200]}")
    if not isinstance(res2, dict):
        return
    c = res2["counts"]
    need(fails, c["new_findings"] == 0, f"run2 new={c['new_findings']}")
    need(fails, c["version_updates"] == 0, f"run2 updates={c['version_updates']}")
    need(fails, c["retractions"] == 0, f"run2 retractions={c['retractions']}")
    need(fails, c["notifications"] == 0, f"run2 notifications={c['notifications']}")
    rep = validate(res2, case2)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_11_contract_shapes(fails):
    for shape, contract, unbound_expect in [
        ("dict", {"notifications": "提醒", "new_findings": "新增", "updates": "版本更新",
                  "risk_score": "自定义评分"}, ["risk_score"]),
        ("list", ["new_findings", "notifications", "reminder_count"], ["reminder_count"]),
        ("text", "请输出 new_findings、notifications 与 reminder_count 三个字段。",
         ["reminder_count"]),
    ]:
        tmp = tempfile.mkdtemp(prefix=f"lt-t11-{shape}-")
        case = simple_case([rec("c1", "Study contract", doi="10.8888/c.1")],
                           output_contract=contract)
        cp = Path(tmp) / "case.json"
        cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
        rc, res, _o, err = run_tool(cp, tmp)
        need(fails, rc == 0, f"{shape}: exit={rc} {err[:200]}")
        if not need(fails, isinstance(res, dict), f"{shape}: no result"):
            continue
        need(fails, res["output_contract_shape"] == shape,
             f"{shape}: shape={res['output_contract_shape']}")
        need(fails, res["output_contract_unbound"] == unbound_expect,
             f"{shape}: unbound={res['output_contract_unbound']}")
        for f in unbound_expect:
            need(fails, res.get(f, "MISSING") is None, f"{shape}: {f} 应为 null")
        need(fails, res["status"] == "partial", f"{shape}: status={res['status']}")
        if shape == "dict":
            need(fails, "updates" in res and isinstance(res["updates"], list),
                 "dict: updates 别名未绑定")
        rep = validate(res, case)
        need(fails, rep["valid"], f"{shape}: validate errors={rep['errors']}")
        shutil.rmtree(tmp, ignore_errors=True)


def test_12_invalid_inputs(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t12-")
    bad = Path(tmp) / "bad.json"
    bad.write_text("{bad json", encoding="utf-8")
    rc, res, _o, err = run_tool(bad, tmp, "out_bad")
    need(fails, rc == 2, f"bad json exit={rc}")
    if isinstance(res, dict):
        need(fails, res["status"] == "input_error", f"bad json status={res['status']}")
        need(fails, res["case_id"] is None, f"bad json case_id={res['case_id']}")
        need(fails, res["errors"], "bad json errors 为空")
        rep = validate(res, None)
        need(fails, rep["valid"], f"bad json validate errors={rep['errors']}")
    else:
        fails.append("bad json 未写出 result.json")
    lst = Path(tmp) / "list.json"
    lst.write_text("[1,2,3]", encoding="utf-8")
    rc, res, _o, err = run_tool(lst, tmp, "out_list")
    need(fails, rc == 2, f"list exit={rc}")
    if isinstance(res, dict):
        need(fails, res["status"] == "input_error", f"list status={res['status']}")
    noid = Path(tmp) / "noid.json"
    noid.write_text(json.dumps({"window": base_window(), "records": []}), encoding="utf-8")
    rc, res, _o, err = run_tool(noid, tmp, "out_noid")
    need(fails, rc == 2, f"noid exit={rc}")
    if isinstance(res, dict):
        need(fails, res["status"] == "input_error", f"noid status={res['status']}")
        need(fails, res["case_id"] is None, f"noid case_id={res['case_id']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_13_query_relevance(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t13-")
    case = simple_case([
        rec("r1", "Sulfide electrolyte interface stability", doi="10.9999/r.1"),
        rec("r2", "Sulfide electrolyte design", doi="10.9999/r.2"),
        rec("r3", "Perovskite solar cell", doi="10.9999/r.3"),
    ], subscription={"topic": "sulfide electrolyte", "keywords": ["interface stability"]})
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["new_findings"] == 2, f"new={c['new_findings']}")
    need(fails, c["not_relevant"] == 1, f"not_relevant={c['not_relevant']}")
    need(fails, any(n["chain_id"] == "doi:10.9999/r.1" for n in res["result"]["new_findings"]),
         "r1 未成为新增")
    nf = res["result"]["new_findings"][0]
    need(fails, nf.get("matched_terms"), "matched_terms 为空")
    need(fails, any(e.get("field") == "matched_terms" for e in nf.get("evidence", [])),
         "证据缺少 matched_terms")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_14_restricted_and_materials_gaps(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t14-")
    (Path(tmp) / "paper.pdf").write_bytes(b"%PDF-1.4\n%fake\n")
    case = simple_case([
        rec("ok", "Study available", doi="10.6666/ok.1"),
        rec("res", "Study restricted", doi="10.6666/res.1", access="restricted"),
    ], materials=["missing.json", "paper.pdf"])
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["records_usable"] == 1, f"usable={c['records_usable']}")
    need(fails, c["records_restricted"] == 1, f"restricted={c['records_restricted']}")
    need(fails, c["new_findings"] == 1, f"new={c['new_findings']}")
    codes = {g["code"] for g in res["gaps"]}
    for code in ("source_access_limited", "material_missing", "material_unparsed"):
        need(fails, code in codes, f"gaps 缺 {code}，codes={codes}")
    need(fails, res["status"] == "partial", f"status={res['status']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_15_title_conflict_not_merged(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t15-")
    case = simple_case([
        rec("t1", "Study duplicate title", date="2026-01-10", doi="10.5555/t.1"),
        rec("t2", "Study duplicate title", date="2026-01-11", doi="10.5555/t.2"),
    ])
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["chains_total"] == 2, f"chains={c['chains_total']}（同标题不同 DOI 不应合并）")
    need(fails, c["new_findings"] == 2, f"new={c['new_findings']}")
    codes = {g["code"] for g in res["gaps"]}
    need(fails, "possible_duplicate_unmerged" in codes, f"gaps={codes}")
    ucodes = {u["code"] for u in res["uncertainties"]}
    need(fails, "possible_duplicate_title_key" in ucodes, f"uncertainties={ucodes}")
    need(fails, res["status"] == "partial", f"status={res['status']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_16_empty_records_and_missing_window(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t16-")
    case = {"case_id": "c-empty", "subscription": {"topic": "study"},
            "window": base_window(), "records": [],
            "output_contract": {"notifications": "x"}}
    cp = Path(tmp) / "case_empty.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp, "out_empty")
    need(fails, rc == 0, f"empty exit={rc} {err[:200]}")
    if isinstance(res, dict):
        need(fails, res["status"] == "insufficient_evidence", f"empty status={res['status']}")
        need(fails, any(g["code"] == "no_records" for g in res["gaps"]), "缺 no_records gap")
        rep = validate(res, case)
        need(fails, rep["valid"], f"empty validate errors={rep['errors']}")
    case2 = {"case_id": "c-nowin", "subscription": {"topic": "study"},
             "records": [rec("w1", "Study windowless", doi="10.2222/w.1")],
             "output_contract": {"notifications": "x"}}
    cp2 = Path(tmp) / "case_nowin.json"
    cp2.write_text(json.dumps(case2, ensure_ascii=False), encoding="utf-8")
    rc, res2, _o2, err2 = run_tool(cp2, tmp, "out_nowin")
    need(fails, rc == 0, f"nowin exit={rc} {err2[:200]}")
    if isinstance(res2, dict):
        need(fails, res2["status"] == "partial", f"nowin status={res2['status']}")
        need(fails, any(g["code"] == "window_missing" for g in res2["gaps"]), "缺 window_missing gap")
        need(fails, res2["counts"]["notifications"] == 0, "nowin 不应有提醒")
        rep = validate(res2, case2)
        need(fails, rep["valid"], f"nowin validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_17_material_files(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t17-")
    mats = Path(tmp) / "mats"
    mats.mkdir()
    (mats / "records.jsonl").write_text(
        json.dumps({"record_id": "m1", "title": "Study material jsonl",
                    "doi": "10.3333/m.1", "publication_date": "2026-01-11",
                    "type": "journal-article", "source": "crossref"}) + "\n" +
        json.dumps({"record_id": "old", "title": "Study material old",
                    "doi": "10.3333/old.1", "publication_date": "2019-01-01",
                    "type": "journal-article", "source": "crossref"}) + "\n",
        encoding="utf-8")
    (mats / "snapshot.json").write_text(json.dumps(
        {"entries": [{"key": "doi:10.3333/old.1", "date": "2019-01-01"}]}), encoding="utf-8")
    (mats / "extra.csv").write_text(
        "record_id,title,doi,date,source\n"
        "m2,Study material csv,10.3333/m.2,2026-01-12,crossref\n", encoding="utf-8")
    case = {"case_id": "c-mat", "subscription": {"topic": "study"},
            "window": base_window(),
            "materials": ["mats/records.jsonl", "mats/snapshot.json", "mats/extra.csv"],
            "output_contract": {"notifications": "x", "new_findings": "y"}}
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["records_total"] == 3, f"records_total={c['records_total']}")
    need(fails, c["new_findings"] == 2, f"new={c['new_findings']}")
    need(fails, c["notifications"] == 2, f"notif={c['notifications']}")
    need(fails, c["late_indexed_old"] == 1, f"late={c['late_indexed_old']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_18_duplicate_record_ids(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t18-")
    case = simple_case([
        {"record_id": "dup", "title": "Study one", "doi": "10.4444/d.1",
         "publication_date": "2026-01-10", "type": "journal-article", "source": "crossref"},
        {"record_id": "dup", "title": "Study two", "doi": "10.4444/d.2",
         "publication_date": "2026-01-11", "type": "journal-article", "source": "crossref"},
    ])
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    need(fails, any("duplicate_record_id" in w or "重复" in w for w in res["warnings"]),
         f"warnings={res['warnings']}")
    rids = sorted(r["record_id"] for ch in res["result"]["chains"] for r in ch["records"])
    need(fails, rids == ["dup", "dup#2"], f"record_ids={rids}")
    need(fails, res["counts"]["new_findings"] == 2, f"new={res['counts']['new_findings']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_19_invalid_window_date(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t19-")
    case = simple_case([rec("bw", "Study bad window", doi="10.5555/bw.1")],
                       window={"since": "not-a-date", "until": "2026-02-01T00:00:00+00:00",
                               "timezone": "+00:00"})
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    codes = {g["code"] for g in res["gaps"]}
    need(fails, "invalid_window_date" in codes, f"gaps={codes}")
    need(fails, res["result"]["window"]["complete"] is False, "window.complete 应为 false")
    need(fails, res["status"] == "partial", f"status={res['status']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_20_precision_and_validation_adversarial(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t20-")
    case = simple_case([
        rec("mo", "Study month precision", date="2026-01", doi="10.5555/mo.1"),
        rec("yr", "Study year precision", date="2026", doi="10.5555/yr.1"),
    ])
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0, f"exit={rc} {err[:200]}")
    if not need(fails, isinstance(res, dict), "no result"):
        return
    c = res["counts"]
    need(fails, c["new_findings"] == 1, f"new={c['new_findings']}")
    ucodes = {u["code"] for u in res["uncertainties"]}
    need(fails, "date_precision_month" in ucodes, f"uncertainties={ucodes}")
    need(fails, "date_precision_insufficient" in {g["code"] for g in res["gaps"]},
         f"gaps={res['gaps']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    # 对抗校验：篡改 result.json 应被 validator 拒绝
    bad = copy.deepcopy(res)
    bad["counts"]["new_findings"] = 99
    rep_bad = validate_output.validate_result(bad, case=case, strict=False)
    need(fails, not rep_bad["valid"], "校验器未发现 counts 不一致")
    bad2 = copy.deepcopy(res)
    bad2["result"]["notifications"] = []
    rep_bad2 = validate_output.validate_result(bad2, case=case, strict=False)
    need(fails, not rep_bad2["valid"], "校验器未发现 notifications 与 counts 不一致")
    bad3 = copy.deepcopy(res)
    for nt in bad3["result"]["notifications"]:
        nt["delivery"]["sent"] = True
    rep_bad3 = validate_output.validate_result(bad3, case=case, strict=False)
    need(fails, not rep_bad3["valid"], "校验器未发现 delivery.sent=true")
    shutil.rmtree(tmp, ignore_errors=True)


def test_21_dedupe_toggle_false(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t21-")
    case = simple_case([
        rec("d1", "Study of catalysts", doi="10.5555/dup.1", source="crossref"),
        rec("d2", "Study of catalysts", date="2026-01-11", doi="https://doi.org/10.5555/dup.1",
            source="openalex"),
    ], subscription={"topic": "study", "alerts": {"dedupe": False}})
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp, "out1")
    need(fails, rc == 0 and isinstance(res, dict), f"exit={rc} {err[:200]}")
    if not isinstance(res, dict):
        return
    c = res["counts"]
    need(fails, c["chains_total"] == 2, f"dedupe=false chains={c['chains_total']}")
    need(fails, c["new_findings"] == 2, f"dedupe=false new={c['new_findings']}")
    need(fails, c["duplicate_records"] == 0, f"dedupe=false dups={c['duplicate_records']}")
    need(fails, c["notifications"] == 2, f"dedupe=false notif={c['notifications']}")
    need(fails, res["result"]["coverage"]["rules"]["dedupe"] is False, "coverage.rules.dedupe 应为 false")
    need(fails, any(u["code"] == "dedupe_disabled" for u in res["uncertainties"]),
         "缺少 dedupe_disabled 不确定性提示")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    # 续接快照后依然幂等
    case2 = copy.deepcopy(case)
    case2["case_id"] = "case-test-run2"
    case2["previous_snapshot"] = res["result"]["next_snapshot"]
    cp2 = Path(tmp) / "case2.json"
    cp2.write_text(json.dumps(case2, ensure_ascii=False), encoding="utf-8")
    rc2, res2, _o2, err2 = run_tool(cp2, tmp, "out2")
    need(fails, rc2 == 0 and isinstance(res2, dict), f"run2 exit={rc2} {err2[:200]}")
    if isinstance(res2, dict):
        need(fails, res2["counts"]["new_findings"] == 0 and res2["counts"]["notifications"] == 0,
             f"run2 应幂等：{res2['counts']}")
        rep2 = validate(res2, case2)
        need(fails, rep2["valid"], f"run2 validate errors={rep2['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_22_version_progression_and_same_chain_suppressed(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t22-")
    # 场景1：arXiv v1 在快照中，窗口内来了 v2（同为 preprint 角色，但显式版本号升级）
    case = simple_case([
        rec("ax2", "Study preprint update", date="2026-01-12", arxiv="arXiv:2601.00099v2",
            type="preprint", source="arxiv"),
    ], previous_snapshot={"entries": [
        {"key": "arxiv:2601.00099", "arxiv": "arXiv:2601.00099v1", "version": "preprint",
         "date": "2026-01-02"}]})
    cp = Path(tmp) / "case1.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp, "out1")
    need(fails, rc == 0 and isinstance(res, dict), f"v2 exit={rc} {err[:200]}")
    if isinstance(res, dict):
        need(fails, res["counts"]["version_updates"] == 1, f"v2 updates={res['counts']['version_updates']}")
        need(fails, res["counts"]["notifications"] == 1, f"v2 notif={res['counts']['notifications']}")
        rep = validate(res, case)
        need(fails, rep["valid"], f"v2 validate errors={rep['errors']}")
        # 用 next_snapshot 重跑同一批 v2 记录应幂等
        case_idem = copy.deepcopy(case)
        case_idem["previous_snapshot"] = res["result"]["next_snapshot"]
        cp_i = Path(tmp) / "case1_idem.json"
        cp_i.write_text(json.dumps(case_idem, ensure_ascii=False), encoding="utf-8")
        rc_i, res_i, _oi, _ei = run_tool(cp_i, tmp, "out1_idem")
        if isinstance(res_i, dict):
            need(fails, res_i["counts"]["version_updates"] == 0 and res_i["counts"]["notifications"] == 0,
                 f"v2 幂等失败：{res_i['counts']}")
    # 场景2：窗口内同时存在已见 preprint 与新 published（触发 same_chain_version 抑制，strict 校验通过）
    case_sc = simple_case([
        rec("pre1", "Study chain", date="2026-01-05", doi="10.5555/sc.1", type="preprint", source="arxiv"),
        rec("pub1", "Study chain", date="2026-01-20", doi="10.5555/sc.1", type="journal-article",
            source="crossref"),
    ], previous_snapshot={"entries": [{"key": "doi:10.5555/sc.1", "version": "preprint", "date": "2026-01-05"}]})
    cp_sc = Path(tmp) / "case_sc.json"
    cp_sc.write_text(json.dumps(case_sc, ensure_ascii=False), encoding="utf-8")
    rc_sc, res_sc, _osc, err_sc = run_tool(cp_sc, tmp, "out_sc")
    need(fails, rc_sc == 0 and isinstance(res_sc, dict), f"sc exit={rc_sc} {err_sc[:200]}")
    if isinstance(res_sc, dict):
        need(fails, res_sc["counts"]["version_updates"] == 1, f"sc updates={res_sc['counts']}")
        need(fails, any(s["reason"] == "same_chain_version" for s in res_sc["result"]["suppressed"]),
             f"缺少 same_chain_version：{res_sc['result']['suppressed']}")
        rep_sc = validate(res_sc, case_sc)
        need(fails, rep_sc["valid"], f"sc validate errors={rep_sc['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_23_english_month_dates_and_inclusive_day_end(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t23-")
    case = simple_case([
        rec("en1", "Study Jan day", date="15 Jan 2026", doi="10.5555/en.1"),
        rec("en2", "Study end day timestamp", date="2026-01-31T14:30:00Z", doi="10.5555/en.2"),
        rec("en3", "Study month only", date="Jan 2026", doi="10.5555/en.3"),
    ], window={"since": "2026-01-01", "until": "2026-01-31", "timezone": "UTC", "inclusive_end": True})
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0 and isinstance(res, dict), f"exit={rc} {err[:200]}")
    if not isinstance(res, dict):
        return
    need(fails, res["counts"]["new_findings"] == 3, f"counts={res['counts']}")
    need(fails, any(u["code"] == "date_precision_month" for u in res["uncertainties"]),
         "Jan 2026 应记 date_precision_month")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_24_text_snapshot_material_and_case_contract(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t24-")
    (Path(tmp) / "snapshot.txt").write_text("doi:10.5555/seen.1\n", encoding="utf-8")
    case = simple_case([
        rec("s1", "Study already seen", doi="10.5555/seen.1"),
        rec("s2", "Study brand new", doi="10.5555/new.1"),
    ], materials=[{"path": "snapshot.txt", "role": "snapshot"}],
       output_contract="请输出 `Summary`、`newFindings` 与 `nextSnapshot`。")
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0 and isinstance(res, dict), f"exit={rc} {err[:200]}")
    if not isinstance(res, dict):
        return
    need(fails, res["counts"]["new_findings"] == 1, f"new={res['counts']['new_findings']}")
    need(fails, isinstance(res.get("Summary"), str) and res.get("Summary") == res.get("summary"),
         "大小写混合契约字段 Summary 未正确绑定到顶层")
    need(fails, isinstance(res.get("newFindings"), list) and len(res["newFindings"]) == 1,
         "camelCase 契约字段 newFindings 未绑定")
    need(fails, isinstance(res.get("nextSnapshot"), dict), "camelCase 契约字段 nextSnapshot 未绑定")
    need(fails, res["status"] == "answered", f"status={res['status']} gaps={res['gaps']} unc={res['uncertainties']}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    shutil.rmtree(tmp, ignore_errors=True)


def test_25_correction_claim_evidence_and_validator_dup_chain(fails):
    tmp = tempfile.mkdtemp(prefix="lt-t25-")
    case = simple_case([
        rec("c1", "Correction to Study X", date="2026-01-12", doi="10.5555/corr.x",
            type="correction", relations={"corrects": "10.5555/orig.x"}),
    ], previous_snapshot={"entries": [{"key": "doi:10.5555/orig.x", "version": "published", "date": "2025-11-01"}]})
    cp = Path(tmp) / "case.json"
    cp.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    rc, res, _o, err = run_tool(cp, tmp)
    need(fails, rc == 0 and isinstance(res, dict), f"exit={rc} {err[:200]}")
    if not isinstance(res, dict):
        return
    c4 = next((c for c in res["claims"] if c["claim_id"] == "claim-4"), None)
    need(fails, c4 is not None and c4["value"] == 1, f"claim-4={c4}")
    need(fails, c4 and c4["evidence"][0].get("record_ids") == ["c1"],
         f"claim-4 evidence 缺更正 record_id：{c4}")
    rep = validate(res, case)
    need(fails, rep["valid"], f"validate errors={rep['errors']}")
    bad = copy.deepcopy(res)
    bad["result"]["chains"].append(copy.deepcopy(bad["result"]["chains"][0]))
    rep_bad = validate_output.validate_result(bad, case=case, strict=False)
    need(fails, not rep_bad["valid"], "校验器未拒绝重复 chain_id")
    shutil.rmtree(tmp, ignore_errors=True)


TESTS = [
    ("T1  公开示例（EXAMPLE ONLY）端到端", test_01_public_example),
    ("T2  去重与标识符归一化（DOI/arXiv 变体）", test_02_dedupe_normalization),
    ("T3  时间窗边界与时区换算", test_03_window_boundary_timezone),
    ("T4  延迟入库旧文献抑制", test_04_late_indexed_old),
    ("T5  缺失日期与仅年份精度", test_05_missing_date_and_year_precision),
    ("T6  窗口之后日期抑制", test_06_after_window),
    ("T7  时区缺失回退 UTC", test_07_timezone_defaulted),
    ("T8  撤稿/更正与目标未知", test_08_retraction_and_correction),
    ("T9  提醒上限与类型开关", test_09_alert_rules_limit_and_disable),
    ("T10 快照衔接幂等性", test_10_idempotent_snapshot_chaining),
    ("T11 output_contract 三种形状与未绑定字段", test_11_contract_shapes),
    ("T12 非法 JSON/顶层列表/缺 case_id", test_12_invalid_inputs),
    ("T13 查询相关性筛选与证据", test_13_query_relevance),
    ("T14 受限来源与材料缺口", test_14_restricted_and_materials_gaps),
    ("T15 同标题不同 DOI 不合并", test_15_title_conflict_not_merged),
    ("T16 空记录与缺窗口", test_16_empty_records_and_missing_window),
    ("T17 材料文件 JSONL/JSON/CSV", test_17_material_files),
    ("T18 record_id 重复改名", test_18_duplicate_record_ids),
    ("T19 窗口日期非法", test_19_invalid_window_date),
    ("T20 年月精度与校验器对抗篡改", test_20_precision_and_validation_adversarial),
    ("T21 rules.dedupe=false 开关与幂等续接", test_21_dedupe_toggle_false),
    ("T22 版本号递增(v1->v2)与 same_chain_version 严格校验", test_22_version_progression_and_same_chain_suppressed),
    ("T23 英文月份日期与 inclusive_end=true 日期终点", test_23_english_month_dates_and_inclusive_day_end),
    ("T24 文本快照材料与大小写/camelCase 契约绑定", test_24_text_snapshot_material_and_case_contract),
    ("T25 更正条目 claim-4 证据与重复 chain_id 拒绝", test_25_correction_claim_evidence_and_validator_dup_chain),
]


def main():
    passed = failed = 0
    for name, fn in TESTS:
        fails = []
        try:
            fn(fails)
        except Exception as e:
            fails.append(f"异常：{type(e).__name__}: {e}")
        if fails:
            failed += 1
            print(f"FAIL {name}")
            for f in fails:
                print("     - " + f)
        else:
            passed += 1
            print(f"PASS {name}")
        RESULTS.append((name, not fails, fails))
    print(f"SUMMARY passed={passed} failed={failed} total={len(TESTS)}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
