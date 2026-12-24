#!/usr/bin/env python3
"""Comprehensive offline self-test & adversarial suite for challenge-4ca18f1d.

Run:
  python -B -X utf8 tests/run_selftest.py
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "terminology_tool.py"
HARBOR = ROOT / "scripts" / "harbor_runner.py"

ALLOWED_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}
SECRET_RE = re.compile(
    r"(?:sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)

PASS = 0
FAIL = 0


def run_tool(*args, cwd=None):
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(TOOL), *args],
        capture_output=True, text=True, encoding="utf-8", cwd=cwd,
    )
    return proc.returncode, proc.stdout, proc.stderr


def run_harbor(*args, cwd=None):
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(HARBOR), *args],
        capture_output=True, text=True, encoding="utf-8", cwd=cwd,
    )
    return proc.returncode, proc.stdout, proc.stderr


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name} {detail}")


def write_json(path, data):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    tmp = Path(tempfile.mkdtemp(prefix="term_selftest_"))
    try:
        # ===================================================================
        # 1. Core assemble, bilingual alignment, synonym/polysemy, conflicts
        # ===================================================================
        src_root = tmp / "sources_dir"
        (src_root / "cards").mkdir(parents=True)
        (src_root / "cards" / "s1.md").write_text(
            "# Card S1\n"
            "The first synthetic value is 4.2 and micropore width < 2 nm.\n"
            "Hysteresis in adsorption denotes capillary condensation delay.\n",
            encoding="utf-8",
        )
        (src_root / "cards" / "s2.md").write_text(
            "# Card S2\n"
            "The second synthetic value is 7.1 and micropore width <= 2.5 nm.\n"
            "Hysteresis in magnetics denotes M-H loop lag.\n",
            encoding="utf-8",
        )

        ws = {
            "case_id": "SELFTEST-01",
            "domain": "合成测试领域（仅用于自测）",
            "target_term_count": 6,
            "sources": [
                {"id": "S1", "citation": "AAAAA synthetic source one", "type": "journal-article",
                 "year": "2020", "doi": "10.0000/demo1", "card": "cards/s1.md", "read_scope": "全文",
                 "status": "read"},
                {"id": "S2", "citation": "BBBBB synthetic source two", "type": "book",
                 "year": "2019", "card": "cards/s2.md", "read_scope": "第2章", "status": "partial"},
                {"id": "S2-dup", "citation": "BBBBB synthetic source two", "type": "book",
                 "year": "2019", "card": "cards/s2.md", "read_scope": "第2章", "status": "partial"},
                {"id": "S3", "citation": "CCCCC missing source", "status": "missing"},
            ],
            "evidence": [
                {"id": "E1", "source_id": "S1",
                 "quote": "The first synthetic value is 4.2 and micropore width < 2 nm.",
                 "locator": "p.1 §1", "read_scope": "全文", "support_type": "definition"},
                {"id": "E2", "source_id": "S2-dup",
                 "quote": "The second synthetic value is 7.1 and micropore width <= 2.5 nm.",
                 "locator": "ch2 p.12", "read_scope": "第2章", "support_type": "definition"},
                {"id": "E3", "source_id": "S404", "quote": "orphan", "locator": "p.9",
                 "read_scope": "全文"},
                {"id": "E4", "source_id": "S1", "quote": "no locator", "read_scope": "全文"},
                {"id": "E-FAKE", "source_id": "S1",
                 "quote": "This fabricated sentence is NOT in card s1.md!",
                 "locator": "p.99", "read_scope": "全文"},
                {"id": "E-H1", "source_id": "S1",
                 "quote": "Hysteresis in adsorption denotes capillary condensation delay.",
                 "locator": "p.2", "read_scope": "全文"},
                {"id": "E-H2", "source_id": "S2",
                 "quote": "Hysteresis in magnetics denotes M-H loop lag.",
                 "locator": "ch2 p.14", "read_scope": "第2章"},
            ],
            "terms": [
                {"id": "T0001", "en": "Alpha term", "zh": "甲术语", "subfield": "子方向一",
                 "definition": "甲的草案定义", "usage_boundary": "仅用于合成测试",
                 "aliases": ["alpha-term", "Alpha synonym"], "evidence_ids": ["E1", "E2"]},
                {"id": "T0002", "en": "Beta term", "zh": "乙术语", "subfield": "子方向一",
                 "definition": "乙的草案定义", "usage_boundary": "仅用于合成测试",
                 "aliases": [], "evidence_ids": ["E2"]},
                {"id": "", "en": "Alpha  Term", "zh": "另一个甲", "subfield": "子方向一",
                 "definition": "重复表达式", "boundary": "b", "aliases": [],
                 "evidence_ids": ["E1"]},
                {"id": "", "en": "Alpha synonym", "zh": "甲同义词", "subfield": "子方向一",
                 "definition": "命中已有别名", "boundary": "b", "aliases": [],
                 "evidence_ids": ["E1"]},
                {"id": "", "en": "Beta terms", "zh": "乙术语复数", "subfield": "子方向一",
                 "definition": "单复数重复", "boundary": "b", "aliases": [],
                 "evidence_ids": ["E2"]},
                {"id": "T0003", "en": "No evidence term", "zh": "无证据",
                 "subfield": "子方向二", "definition": "d", "boundary": "b",
                 "aliases": [], "evidence_ids": []},
                {"id": "T0004", "en": "Bad evidence term", "zh": "坏证据",
                 "subfield": "子方向二", "definition": "d", "boundary": "b",
                 "aliases": [], "evidence_ids": ["E404", "E-FAKE"]},
                {"id": "T0005", "en": "Marked pending", "zh": "标记待定",
                 "subfield": "子方向二", "definition": "d", "boundary": "b",
                 "aliases": [], "evidence_ids": ["E1"], "status_hint": "pending",
                 "reason": "简写含义待确认"},
                {"id": "T0006", "en": "Missing field", "zh": "缺字段",
                 "subfield": "", "definition": "", "boundary": "",
                 "aliases": [], "evidence_ids": ["E1"]},
                {"id": "T0007", "en": "Merge source", "zh": "合并源",
                 "subfield": "子方向三", "definition": "d", "boundary": "b",
                 "aliases": ["ms"], "evidence_ids": ["E1"]},
                {"id": "T0008", "en": "Merge target", "zh": "合并目标",
                 "subfield": "子方向三", "definition": "d", "boundary": "b",
                 "aliases": ["mt"], "evidence_ids": ["E2"]},
                {"id": "T0009", "en": "Hysteresis", "zh": "滞后（吸附）",
                 "subfield": "吸附等温线", "definition": "吸附脱附不重合。",
                 "usage_boundary": "适用于物理吸附等温线。", "sense": "adsorption",
                 "disambiguation": "与磁学滞后区分", "aliases": [], "evidence_ids": ["E-H1"]},
                {"id": "T0010", "en": "Hysteresis", "zh": "滞后（磁学）",
                 "subfield": "磁学表征", "definition": "磁化强度滞后现象。",
                 "usage_boundary": "适用于磁学 M-H 曲线。", "sense": "magnetics",
                 "disambiguation": "与吸附滞后区分", "aliases": [], "evidence_ids": ["E-H2"]},
                {"id": "T0011", "en": "中文错位词", "zh": "Swapped English",
                 "subfield": "子方向二", "definition": "中英互换测试", "usage_boundary": "b",
                 "aliases": [], "evidence_ids": ["E1"]},
                {"id": "T0012", "en": "NLDFT", "zh": "NLDFT",
                 "subfield": "子方向二", "definition": "未译中文", "usage_boundary": "b",
                 "aliases": [], "evidence_ids": ["E1"]},
            ],
            "merges": [
                {"from": "T0007", "into": "T0008", "reason": "同义合并（合成测试）"}
            ],
            "changes": [
                {"request_id": "R1", "term_id": "T0001", "op": "update", "field": "definition",
                 "before": "旧", "after": "新", "reason": "测试变更记录", "evidence_ids": ["E1"]}
            ],
            "run_log": {
                "steps": ["读取合成卡片", "摘录合成引文", "组装术语库"],
                "tools": ["terminology_tool.py", "read"],
                "limitations": ["合成测试数据，非真实文献"],
                "incomplete": [],
                "condition": "selftest",
            },
        }
        ws_path = tmp / "ws1.json"
        write_json(ws_path, ws)
        out1 = tmp / "out1"
        rc, out, err = run_tool("assemble", "--worksheet", str(ws_path), "--outdir", str(out1),
                                "--source-root", str(src_root))
        check("assemble exit 0", rc == 0, err + out[:500])
        res = json.loads(out)
        audit = res["audit"]
        check("assemble audit valid", audit["valid"], str(audit.get("errors")))
        check("assembled 7 files", all((out1 / f).exists() for f in
              ["terms.json", "pending.json", "sources.json", "evidence.json",
               "changes.json", "run-log.json", "summary.md"]))

        terms = json.loads((out1 / "terms.json").read_text(encoding="utf-8"))["terms"]
        pending = json.loads((out1 / "pending.json").read_text(encoding="utf-8"))["terms"]
        evidence = json.loads((out1 / "evidence.json").read_text(encoding="utf-8"))["evidence"]
        sources = json.loads((out1 / "sources.json").read_text(encoding="utf-8"))["sources"]
        changes = json.loads((out1 / "changes.json").read_text(encoding="utf-8"))["changes"]
        runlog = json.loads((out1 / "run-log.json").read_text(encoding="utf-8"))

        term_ids = {t["term_id"] for t in terms}
        check("accepted terms include polysemy T0009/T0010",
              term_ids == {"T0001", "T0002", "T0008", "T0009", "T0010"}, str(term_ids))
        check("fabricated quote E-FAKE dropped by verbatim grounding",
              all(e["evidence_id"] != "E-FAKE" for e in evidence), str([e["evidence_id"] for e in evidence]))
        check("verified_verbatim grounding recorded",
              all(e.get("grounding_status") == "verified_verbatim" for e in evidence), str(evidence))
        check("sources deduped to 3", len(sources) == 3, str([s["source_id"] for s in sources]))

        reasons = {p["en"]: p["status_reason"] for p in pending}
        check("pending: duplicate_expression (exact)", "duplicate_expression" in str(reasons.get("Alpha  Term", "")))
        check("pending: duplicate_expression (alias)", "duplicate_expression" in str(reasons.get("Alpha synonym", "")))
        check("pending: duplicate_expression (plural)", "duplicate_expression" in str(reasons.get("Beta terms", "")))
        check("pending: bilingual_swapped", "bilingual_swapped" in str(reasons.get("中文错位词", "")))
        check("pending: bilingual_unaligned", "bilingual_unaligned" in str(reasons.get("NLDFT", "")))
        check("pending: missing_evidence for T0004 (E-FAKE dropped)",
              str(reasons.get("Bad evidence term", "")).startswith("missing_evidence"), str(reasons))
        check("merge aliases + evidence_ids forwarded",
              "合并源" in next(t for t in terms if t["term_id"] == "T0008")["aliases"]
              and "E1" in next(t for t in terms if t["term_id"] == "T0008")["evidence_ids"])

        # Cross-document conflicts detected
        conflict_types = {c["type"] for c in runlog.get("conflicts", [])}
        check("cross-source boundary conflict + bilingual conflict detected",
              "cross_source_boundary_conflict" in conflict_types
              and "bilingual_mapping_conflict" in conflict_types,
              str(conflict_types))
        check("polysemy_homonym_pairs recorded", len(runlog.get("polysemy_homonym_pairs", [])) == 1)
        check("json has no BOM", not (out1 / "terms.json").read_bytes().startswith(b"\xef\xbb\xbf"))

        # --- audit negative: tampered quote / dangling ref / bidirectional link ---
        BAD = tmp / "badout"
        shutil.copytree(out1, BAD)
        evj = json.loads((BAD / "evidence.json").read_text(encoding="utf-8"))
        evj["evidence"][0]["quote"] = "Tampered non-verbatim quote"
        write_json(BAD / "evidence.json", evj)
        rc, out, _ = run_tool("audit", "--dir", str(BAD), "--source-root", str(src_root))
        check("audit catches tampered quote against local source (rc=1)",
              rc == 1 and not json.loads(out)["valid"], out[:300])

        BAD2 = tmp / "badout2"
        shutil.copytree(out1, BAD2)
        evj2 = json.loads((BAD2 / "evidence.json").read_text(encoding="utf-8"))
        evj2["evidence"][0]["term_ids"] = []
        write_json(BAD2 / "evidence.json", evj2)
        rc, out, _ = run_tool("audit", "--dir", str(BAD2))
        check("audit catches broken bidirectional evidence.term_ids link (rc=1)",
              rc == 1 and not json.loads(out)["valid"], out[:300])

        # --- export-csv ---
        csvdir = tmp / "csv"
        rc, out, _ = run_tool("export-csv", "--dir", str(out1), "--outdir", str(csvdir))
        check("export-csv ok", rc == 0 and json.loads(out)["ok"], out[:300])

        # ===================================================================
        # 2. Maintain mode: merge/update/pend/promote/add/verify/no_change
        # ===================================================================
        mws = {
            "case_id": "SELFTEST-01",
            "domain": "合成测试领域（仅用于自测）",
            "sources": [],
            "evidence": [{"id": "E9", "source_id": "S1",
                          "quote": "The first synthetic value is 4.2", "locator": "p.1 §1",
                          "read_scope": "全文"}],
            "operations": [
                {"op": "merge", "id": "T0002", "into": "T0001", "reason": "乙并入甲（测试）"},
                {"op": "update", "id": "T0001", "field": "definition", "new": "更新后的定义",
                 "reason": "按 R2 修订"},
                {"op": "update", "id": "T0001", "field": "usage_boundary", "new": "复核后的边界",
                 "reason": "复核通过"},
                {"op": "pend", "id": "T0008", "reason": "证据强度不足（测试）"},
                {"op": "promote", "id": "T0003", "reason": "补充证据 E9 后收录",
                 "updates": {"evidence_ids": ["E9"]}},
                {"op": "add", "term": {"en": "Added term", "zh": "新增术语",
                                       "subfield": "子方向四", "definition": "新增定义",
                                       "usage_boundary": "测试边界", "aliases": [],
                                       "evidence_ids": ["E9"]},
                 "reason": "按 R3 新增（自动分配 ID）"},
                {"op": "verify", "id": "T0001", "reason": "R4 请求核对定义边界",
                 "result": "边界与引文一致"},
                {"op": "no_change", "id": "T0001", "reason": "R5 请求复核英文",
                 "result": "无需修改"},
            ],
            "run_log": {"steps": ["执行维护操作"], "tools": ["terminology_tool.py"],
                        "limitations": ["合成测试"], "incomplete": [], "condition": "selftest-maintain"},
        }
        mws_path = tmp / "mws.json"
        write_json(mws_path, mws)
        out2 = tmp / "out2"
        rc, out, err = run_tool("maintain", "--base-dir", str(out1), "--worksheet",
                                str(mws_path), "--outdir", str(out2), "--source-root", str(src_root))
        check("maintain exit 0", rc == 0, err + out[:500])
        mres = json.loads(out)
        check("maintain audit valid", mres["audit"]["valid"], str(mres["audit"].get("errors")))
        mterms = json.loads((out2 / "terms.json").read_text(encoding="utf-8"))["terms"]
        mpending = json.loads((out2 / "pending.json").read_text(encoding="utf-8"))["terms"]
        mdict = {t["term_id"]: t for t in mterms}
        pdict = {p["term_id"]: p for p in mpending}
        check("maintain update usage_boundary", mdict["T0001"]["usage_boundary"] == "复核后的边界")
        check("maintain pend T0008 without bogus missing_fields",
              "T0008" in pdict and pdict["T0008"]["status_reason"] == "证据强度不足（测试）")
        check("maintain promote T0003 into collected", "T0003" in mdict and mdict["T0003"]["evidence_ids"] == ["E9"])
        check("maintain auto-ID add term", any(t["en"] == "Added term" for t in mterms))

        # ===================================================================
        # 3. Harbor 2-command runtime tests (CWD-independent, dynamic contract)
        # ===================================================================
        h_in = tmp / "harbor_input"
        h_work = tmp / "harbor_work"
        h_out = tmp / "harbor_output"
        h_cwd = tmp / "unrelated_cwd"
        h_cwd.mkdir()
        (h_in / "materials" / "source-cards").mkdir(parents=True)
        (h_in / "materials" / "source-cards" / "c1.md").write_text(
            "Brunauer-Emmett-Teller (BET) specific surface area is evaluated from N2 adsorption isotherm at 77 K.\n"
            "Micropore volume refers to pores of width < 2 nm.\n",
            encoding="utf-8",
        )
        write_json(h_in / "materials" / "sources.json", {
            "sources": [{
                "id": "SRC-01",
                "citation": "Synthetic IUPAC-like Note 2026",
                "type": "standard",
                "year": "2026",
                "card": "materials/source-cards/c1.md",
                "read_scope": "卡片全文",
                "status": "read",
            }]
        })
        write_json(h_in / "case.json", {
            "case_id": "HARBOR-C02-TEST",
            "mode": "build",
            "domain": "材料科学",
            "subfield": "多孔材料气体吸附",
            "target_term_count": 3,
            "source_index": "materials/sources.json",
            "output_directory": "outputs/C02",
            "output_contract": {
                "type": "object",
                "required": ["case_id", "status", "deliverables", "metrics"],
                "properties": {
                    "case_id": {"type": "string"},
                    "status": {"type": "string", "enum": ["answered", "partial", "insufficient_evidence", "input_error"]},
                    "deliverables": {
                        "type": "object",
                        "required": ["terms", "pending", "evidence"],
                        "additionalProperties": False,
                        "properties": {
                            "terms": {"type": "array"},
                            "pending": {"type": "array"},
                            "evidence": {"type": "array"},
                        },
                    },
                    "metrics": {
                        "type": "object",
                        "required": ["collected_count", "pending_count"],
                        "properties": {
                            "collected_count": {"type": "integer"},
                            "pending_count": {"type": "integer"},
                        },
                    },
                },
            },
        })
        (h_in / "task.md").write_text("# Harbor Task\nBuild bilingual terms.\n", encoding="utf-8")

        # Command 1: intake from unrelated CWD
        rc, out, err = run_harbor("intake", "--input-dir", str(h_in), "--work", str(h_work), "--out", str(h_out), cwd=str(h_cwd))
        check("harbor intake exit 0", rc == 0, err + out[:400])
        check("harbor intake created manifest & skeleton",
              (h_work / "intake_manifest.json").exists() and (h_work / "worksheet_skeleton.json").exists())
        init_res = json.loads((h_out / "result.json").read_text(encoding="utf-8"))
        check("harbor intake wrote initial partial scaffold", init_res["status"] == "partial")

        # Agent writes worksheet with 1 collected + 1 legitimate pending (< target_term_count=3)
        skel = json.loads((h_work / "worksheet_skeleton.json").read_text(encoding="utf-8"))
        skel["evidence"] = [{
            "id": "EV-1",
            "source_id": "SRC-01",
            "quote": "Brunauer-Emmett-Teller (BET) specific surface area is evaluated from N2 adsorption isotherm at 77 K.",
            "locator": "c1.md line 1",
            "read_scope": "卡片全文",
            "support_type": "definition",
        }]
        skel["terms"] = [
            {
                "id": "T0001",
                "en": "BET specific surface area",
                "zh": "BET 比表面积",
                "subfield": "比表面积与孔容",
                "definition": "由 77 K 氮气吸附等温线按 BET 方法计算得到的比表面积。",
                "usage_boundary": "需满足适用相对压力范围。",
                "aliases": ["BET surface area"],
                "evidence_ids": ["EV-1"],
            },
            {
                "id": "P0001",
                "en": "mesopore",
                "zh": "介孔",
                "subfield": "孔尺度与孔径分布",
                "definition": "",
                "usage_boundary": "",
                "aliases": [],
                "evidence_ids": [],
                "status_hint": "pending",
                "status_reason": "missing_evidence：材料 c1.md 未给出介孔定义原文",
            },
        ]
        skel["run_log"]["steps"].append("2. Read c1.md and authored worksheet")
        h_ws = h_work / "worksheet.json"
        write_json(h_ws, skel)

        # Command 2: finalize from unrelated CWD
        rc, out, err = run_harbor("finalize", "--input-dir", str(h_in), "--worksheet", str(h_ws), "--out", str(h_out), cwd=str(h_cwd))
        check("harbor finalize exit 0", rc == 0, err + out[:500])
        fin = json.loads(out)
        check("honest status calibration: valid run with pending + shortfall is 'answered' (not degraded to partial)",
              fin["status"] == "answered", str(fin))
        res_final = json.loads((h_out / "result.json").read_text(encoding="utf-8"))
        check("dynamic output_contract nested deliverables/metrics populated",
              len(res_final["deliverables"]["terms"]) == 1
              and len(res_final["deliverables"]["pending"]) == 1
              and res_final["metrics"]["collected_count"] == 1
              and res_final["metrics"]["pending_count"] == 1,
              str(res_final.get("deliverables")))
        check("output_directory mirror written",
              (h_out / "outputs" / "C02" / "terms.json").exists())

        # Harbor maintain mode (C03 style) end-to-end test
        m_in = tmp / "harbor_maintain_in"
        m_work = tmp / "harbor_maintain_work"
        m_out = tmp / "harbor_maintain_out"
        (m_in / "materials" / "source-cards").mkdir(parents=True)
        (m_in / "materials" / "source-cards" / "m1.md").write_text(
            "Total pore volume is determined from N2 uptake at p/p0 = 0.99.\n", encoding="utf-8"
        )
        write_json(m_in / "materials" / "sources.json", {
            "sources": [{"id": "MS1", "citation": "Maintain Card 2026", "card": "materials/source-cards/m1.md", "read_scope": "全文", "status": "read"}]
        })
        write_json(m_in / "materials" / "existing-evidence.json", {
            "evidence": [{"id": "ME1", "source_id": "MS1", "quote": "Total pore volume is determined from N2 uptake at p/p0 = 0.99.", "locator": "m1.md L1", "read_scope": "全文"}]
        })
        write_json(m_in / "materials" / "existing-library.json", {
            "terms": [{"term_id": "T0001", "en": "total pore volume", "zh": "总孔容", "subfield": "孔容", "definition": "旧定义", "usage_boundary": "旧边界", "aliases": [], "evidence_ids": ["ME1"], "status": "collected"}]
        })
        write_json(m_in / "materials" / "change-requests.json", {
            "requests": [{"request_id": "CR1", "op": "update", "target": "T0001", "note": "更新边界"}]
        })
        write_json(m_in / "input.json", {
            "case_id": "HARBOR-C03-TEST", "mode": "maintain", "domain": "材料科学",
            "subfield": "多孔材料", "target_term_count": 2,
            "source_index": "materials/sources.json",
            "existing_library": "materials/existing-library.json",
            "evidence_file": "materials/existing-evidence.json",
            "change_requests": "materials/change-requests.json",
        })
        rc, out, err = run_harbor("intake", "--input-dir", str(m_in), "--work", str(m_work), "--out", str(m_out), cwd=str(h_cwd))
        check("harbor maintain intake exit 0", rc == 0, err + out[:400])
        mskel = json.loads((m_work / "worksheet_skeleton.json").read_text(encoding="utf-8"))
        check("maintain skeleton keeps terms empty and exposes existing_terms_reference",
              mskel["terms"] == [] and len(mskel.get("existing_terms_reference", [])) == 1)
        mskel["operations"] = [
            {"op": "update", "id": "T0001", "field": "usage_boundary", "new": "p/p0 = 0.99 处液氮等效体积", "reason": "按 CR1 核对原文更新", "request_id": "CR1"}
        ]
        m_ws = m_work / "worksheet.json"
        write_json(m_ws, mskel)
        rc, out, err = run_harbor("finalize", "--input-dir", str(m_in), "--worksheet", str(m_ws), "--out", str(m_out), cwd=str(h_cwd))
        check("harbor maintain finalize exit 0 and answered",
              rc == 0 and json.loads(out)["status"] == "answered", err + out[:400])

        # Adversarial Harbor checks: tamper contract & finite JSON & unread status & empty/corrupt input
        bad_res = dict(res_final)
        del bad_res["metrics"]["pending_count"]
        write_json(h_out / "result.json", bad_res)
        rc, out, _ = run_harbor("verify", "--input-dir", str(h_in), "--out", str(h_out))
        check("harbor verify catches missing nested output_contract key (rc=1)", rc == 1, out[:300])

        # NaN rejection
        nan_ws = tmp / "nan_ws.json"
        nan_ws.write_text('{"case_id": "NAN", "terms": [], "score": NaN}', encoding="utf-8")
        rc, out, _ = run_tool("assemble", "--worksheet", str(nan_ws), "--outdir", str(tmp / "nan_out"))
        check("non-finite NaN rejected (rc=2)", rc == 2 and "non-finite" in out, out[:300])

        # Empty input -> insufficient_evidence; corrupt JSON -> input_error
        empty_in = tmp / "empty_in"
        empty_in.mkdir()
        write_json(empty_in / "case.json", {"case_id": "EMPTY-01", "mode": "build"})
        rc, _, _ = run_harbor("intake", "--input-dir", str(empty_in), "--work", str(tmp / "ew"), "--out", str(tmp / "eo"))
        eo_res = json.loads((tmp / "eo" / "result.json").read_text(encoding="utf-8"))
        check("empty input dir -> insufficient_evidence", rc == 0 and eo_res["status"] == "insufficient_evidence", str(eo_res))

        corrupt_in = tmp / "corrupt_in"
        corrupt_in.mkdir()
        (corrupt_in / "case.json").write_text("{bad json", encoding="utf-8")
        rc, _, _ = run_harbor("intake", "--input-dir", str(corrupt_in), "--work", str(tmp / "cw"), "--out", str(tmp / "co"))
        co_res = json.loads((tmp / "co" / "result.json").read_text(encoding="utf-8"))
        check("corrupt case.json -> input_error", rc == 1 and co_res["status"] == "input_error", str(co_res))

        # ===================================================================
        # 4. Package hygiene, extension whitelist, SKILL.md/SUBMISSION/GITHUB_URL
        # ===================================================================
        all_files = [p for p in ROOT.rglob("*") if p.is_file()]
        all_dirs = [p for p in ROOT.rglob("*") if p.is_dir()]
        check("compact package file count (10-18 files)", 10 <= len(all_files) <= 18, f"got {len(all_files)}")
        check("strict extension whitelist",
              all(p.suffix.lower() in ALLOWED_EXTS for p in all_files),
              str([p.name for p in all_files if p.suffix.lower() not in ALLOWED_EXTS]))
        check("zero __pycache__ or .pyc",
              not any("__pycache__" in p.parts or p.suffix == ".pyc" for p in list(ROOT.rglob("*"))))
        check("zero symlinks", not any(p.is_symlink() for p in list(ROOT.rglob("*"))))
        check("zero BOM and zero secrets across package",
              all(not p.read_bytes().startswith(b"\xef\xbb\xbf") for p in all_files)
              and all(not SECRET_RE.search(p.read_text(encoding="utf-8", errors="replace")) for p in all_files))

        skill_lines = (ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
        skill_txt = "\n".join(skill_lines)
        check("SKILL.md line count in 110-180", 110 <= len(skill_lines) <= 180, f"lines={len(skill_lines)}")
        check("SKILL.md uses /skills/weekly-skill/ mandatory 2-command workflow",
              "/skills/weekly-skill/scripts/harbor_runner.py intake" in skill_txt
              and "/skills/weekly-skill/scripts/harbor_runner.py finalize" in skill_txt)

        sub_txt = (ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        h1_h2 = [ln.strip() for ln in sub_txt.splitlines() if re.match(r"^#{1,2}\s+", ln.strip())]
        check("SUBMISSION.md has exact 3 sections (好任务, 好作品, 好效果)",
              len(h1_h2) == 3 and h1_h2 == ["# 好任务", "# 好作品", "# 好效果"],
              str(h1_h2))

        gh_line1 = (ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0].strip()
        check("GITHUB_URL.txt line 1 exact match",
              gh_line1 == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-4ca18f1d",
              gh_line1)

        # Shipped library & examples
        rc, out, _ = run_tool("audit", "--dir", str(ROOT / "library"))
        check("shipped library audits valid", rc == 0 and json.loads(out)["valid"], out[:400])
        rc, out, _ = run_tool("assemble", "--worksheet", str(ROOT / "examples" / "demo_worksheet.json"),
                              "--outdir", str(tmp / "demo_out"))
        check("demo_worksheet assembles and audits valid", rc == 0 and json.loads(out)["audit"]["valid"], out[:400])
        rc, out, _ = run_tool("plan", "--input", str(ROOT / "examples" / "public_task_input.json"),
                              "--out", str(tmp / "pub_plan.json"))
        check("public_task_input plans cleanly", rc == 0 and json.loads(out)["ok"], out[:300])

        print(f"\nRESULT: {PASS} passed, {FAIL} failed")
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
