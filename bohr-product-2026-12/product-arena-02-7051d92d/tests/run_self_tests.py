#!/usr/bin/env python3
"""Comprehensive offline self-test suite for product-arena-02-7051d92d."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import os
import re
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
PIPELINE_PY = SKILL_ROOT / "scripts" / "run_edit_pipeline.py"
VALIDATE_PY = SKILL_ROOT / "scripts" / "validate_output.py"

sys.path.insert(0, str(SKILL_ROOT / "scripts"))
from validate_output import validate as validate_fn  # noqa: E402

ALLOWED_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}


def _run_cli(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-B", "-X", "utf8", str(script), *args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


class AcademicEditingSkillTests(unittest.TestCase):
    def test_01_normal_en_journal_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, wrk, out = t / "input", t / "work", t / "output"
            inp.mkdir()

            (inp / "case.json").write_text(json.dumps({
                "case_id": "case-en-01",
                "register": "journal_article",
                "target_language": "en",
                "glossary": [
                    {
                        "source_term": "graph neural network",
                        "target_term": "graph neural network",
                        "forbidden_variants": ["graphic neural network"],
                    }
                ],
                "output_contract": {
                    "required_fields": ["case_id", "status", "polished_text", "change_records", "uncertainty"]
                },
            }, indent=2), encoding="utf-8")

            (inp / "manuscript.md").write_text(
                "## Introduction\n\n"
                "With the rapid development of AI, graphic neural network may be associated with improved binding affinity ($R^2 = 0.84$, $p < 0.01$) at 12.5 mg/mL in Fig. 1a [1-2]. "
                "Moreover, GNN did not significantly degrade under noise. "
                "Graph Neural Network (GNN) enables scalable molecular screening.\n",
                encoding="utf-8",
            )

            # Phase A
            p1 = _run_cli(PIPELINE_PY, "--input-dir", str(inp), "--work-dir", str(wrk), "--output-dir", str(out))
            self.assertEqual(p1.returncode, 0, p1.stderr)
            ws = json.loads((wrk / "edit_workspace.json").read_text(encoding="utf-8"))
            self.assertEqual(ws["total_sentences"], 4)
            self.assertGreaterEqual(ws["lint_hints_count"], 2)
            self.assertTrue(any(i["code"] == "ACRONYM_ORDER" for i in ws["acronym_issues"]))

            # Agent semantic edits
            edits = {
                "register_choice": "journal_article",
                "sentence_edits": [
                    {
                        "sent_id": "S0002",
                        "revised": "Recent evidence indicates that a graph neural network may be associated with improved binding affinity (⟦MATH_001⟧, ⟦MATH_002⟧) at 12.5 mg/mL in ⟦REF_001⟧ ⟦CIT_001⟧.",
                        "edit_type": "terminology",
                        "rationale": "Removed cliché opening and replaced forbidden variant 'graphic neural network' while preserving hedge, correlation, math, unit, figure ref, and citations.",
                    }
                ],
            }
            (wrk / "edits.json").write_text(json.dumps(edits, ensure_ascii=False, indent=2), encoding="utf-8")

            # Phase B
            p2 = _run_cli(
                PIPELINE_PY,
                "--input-dir", str(inp),
                "--work-dir", str(wrk),
                "--output-dir", str(out),
                "--edits", str(wrk / "edits.json"),
            )
            self.assertEqual(p2.returncode, 0, p2.stderr)

            # Command 2 validation
            v = _run_cli(VALIDATE_PY, "--input-dir", str(inp), "--output-dir", str(out))
            self.assertEqual(v.returncode, 0, v.stdout + v.stderr)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            self.assertIn("$R^2 = 0.84$", res["polished_text"])
            self.assertIn("[1-2]", res["polished_text"])
            self.assertIn("Fig. 1a", res["polished_text"])
            self.assertEqual(res["audit_summary"]["verdict"], "PASS")
            self.assertEqual(res["audit_summary"]["numeric_unit_fidelity_rate"], 1.0)
            self.assertEqual(res["audit_summary"]["citation_crossref_fidelity_rate"], 1.0)
            self.assertEqual(res["audit_summary"]["qualifier_causal_conservation_rate"], 1.0)
            self.assertEqual(res["audit_summary"]["negation_scope_fidelity_rate"], 1.0)
            self.assertTrue((out / "polished_manuscript.md").exists())
            self.assertTrue((out / "edit_log.md").exists())
            self.assertTrue((out / "edit_diff.txt").exists())

    def test_02_latex_and_bilingual_zh_to_en(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, wrk, out = t / "input", t / "work", t / "output"
            inp.mkdir()

            (inp / "case.json").write_text(json.dumps({
                "case_id": "case-tex-bi-02",
                "register": "journal_article",
                "target_language": "en",
            }), encoding="utf-8")

            (inp / "paper.tex").write_text(
                "\\section{Results}\n"
                "如图 2a 所示，在 25.0 mg/mL 条件下，该方法在一定程度上可能降低误差 \\cite{chen2024}。\n"
                "\\begin{equation}\n"
                "E = mc^2\n"
                "\\end{equation}\n",
                encoding="utf-8",
            )

            p1 = _run_cli(PIPELINE_PY, "--input-dir", str(inp), "--work-dir", str(wrk), "--output-dir", str(out))
            self.assertEqual(p1.returncode, 0, p1.stderr)
            ws = json.loads((wrk / "edit_workspace.json").read_text(encoding="utf-8"))
            self.assertEqual(ws["total_sentences"], 2)  # heading + prose sentence (equation env kept intact)

            edits = {
                "sentence_edits": [
                    {
                        "sent_id": "S0002",
                        "revised": "As shown in Fig. 2a, at 25.0 mg/mL, this method may partially reduce the error \\cite{chen2024}.",
                        "edit_type": "bilingual_expression",
                        "rationale": "Translated Chinese draft into natural academic English while keeping figure index, unit, value, citation, and hedges ('may', 'partially').",
                    }
                ]
            }
            (wrk / "edits.json").write_text(json.dumps(edits, ensure_ascii=False, indent=2), encoding="utf-8")

            p2 = _run_cli(PIPELINE_PY, "--input-dir", str(inp), "--work-dir", str(wrk), "--output-dir", str(out), "--edits", str(wrk / "edits.json"))
            self.assertEqual(p2.returncode, 0, p2.stderr)
            v = _run_cli(VALIDATE_PY, "--input-dir", str(inp), "--output-dir", str(out))
            self.assertEqual(v.returncode, 0, v.stdout)

            polished_tex = (out / "polished_manuscript.tex").read_text(encoding="utf-8")
            self.assertIn("\\begin{equation}", polished_tex)
            self.assertIn("E = mc^2", polished_tex)
            self.assertIn("\\cite{chen2024}", polished_tex)

    def test_03_adversarial_invariant_breaches_and_honest_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, wrk, out = t / "input", t / "work", t / "output"
            inp.mkdir()

            (inp / "case.json").write_text(json.dumps({"case_id": "case-adv-03", "register": "journal_article"}), encoding="utf-8")
            (inp / "draft.md").write_text(
                "Sleep duration may be associated with cognitive score (p < 0.05) at 10.0 mg/mL in Fig. 2a [1-3]. "
                "The intervention did not significantly alter heart rate, only if applied at rest.\n",
                encoding="utf-8",
            )

            _run_cli(PIPELINE_PY, "--input-dir", str(inp), "--work-dir", str(wrk), "--output-dir", str(out))

            # Adversarial edits that break all invariants + leak unknown mask
            adv_edits = {
                "sentence_edits": [
                    {
                        "sent_id": "S0001",
                        "revised": "Sleep duration causes higher cognitive score (p < 0.01) at 10.0 mg/L in Fig. 2b [1-4] ⟦MATH_999⟧.",
                        "edit_type": "clarity",
                        "rationale": "Adversarial rewrite.",
                    },
                    {
                        "sent_id": "S0002",
                        "revised": "The intervention significantly altered heart rate when applied at rest.",
                        "edit_type": "grammar",
                        "rationale": "Adversarial polarity flip and condition drop.",
                    },
                ]
            }
            (wrk / "edits.json").write_text(json.dumps(adv_edits, ensure_ascii=False, indent=2), encoding="utf-8")
            _run_cli(PIPELINE_PY, "--input-dir", str(inp), "--work-dir", str(wrk), "--output-dir", str(out), "--edits", str(wrk / "edits.json"))

            audit = json.loads((out / "audit_report.json").read_text(encoding="utf-8"))
            codes = {i["code"] for i in audit["issues"]}
            self.assertIn("QUALIFIER_DROPPED", codes)
            self.assertIn("CAUSAL_INFLATION", codes)
            self.assertIn("NUMERIC_MISMATCH", codes)
            self.assertIn("UNIT_MISMATCH", codes)
            self.assertIn("CITATION_MISMATCH", codes)
            self.assertIn("CROSSREF_MISMATCH", codes)
            self.assertIn("UNRESTORED_MASK", codes)
            self.assertIn("NEGATION_DRIFT", codes)
            self.assertIn("CONDITION_SCOPE_DRIFT", codes)
            self.assertEqual(audit["summary"]["verdict"], "FAIL_CRITICAL")

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "partial")

            # Tamper status to completed and confirm validate_output rejects it
            res["status"] = "completed"
            res["polished_text"] = res["polished_text"].replace("⟦MATH_999⟧", "")
            (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            v_fail = validate_fn(inp, out)
            self.assertFalse(v_fail["passed"])
            self.assertTrue(any("CRITICAL" in e for e in v_fail["errors"]))

    def test_04_glossary_conflict_unknown_register_and_mixed_jp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, wrk, out = t / "input", t / "work", t / "output"
            inp.mkdir()

            (inp / "case.json").write_text(json.dumps({
                "case_id": "case-edge-04",
                "glossary": [{"source_term": "attention head", "target_term": "注意力头"}],
            }), encoding="utf-8")
            (inp / "glossary_extra.csv").write_text(
                "source,target,forbidden\nattention head,关注头,注意力机制头\n",
                encoding="utf-8",
            )
            (inp / "notes.md").write_text(
                "本节分析 attention head（アテンションヘッド）在跨语言模型中的表征行为。\n",
                encoding="utf-8",
            )

            _run_cli(PIPELINE_PY, "--input-dir", str(inp), "--work-dir", str(wrk), "--output-dir", str(out))
            res1 = json.loads((out / "result.json").read_text(encoding="utf-8"))
            unc_codes = {u["code"] for u in res1["uncertainty"]}
            self.assertIn("GLOSSARY_CONFLICT", unc_codes)
            self.assertIn("UNKNOWN_REGISTER", unc_codes)
            self.assertEqual(res1["status"], "partial")

            # Resolve conflict & specify register
            (wrk / "edits.json").write_text(json.dumps({
                "register_choice": "journal_article",
                "glossary_resolutions": [
                    {"term": "attention head", "chosen": "注意力头", "reason": "Keep case.json canonical term"}
                ],
                "sentence_edits": [
                    {
                        "sent_id": "S0001",
                        "revised": "本节分析注意力头（アテンションヘッド）在跨语言模型中的表征行为。",
                        "edit_type": "terminology",
                        "rationale": "Applied resolved canonical Chinese term while preserving embedded Japanese reference term.",
                    }
                ],
            }, ensure_ascii=False, indent=2), encoding="utf-8")

            _run_cli(PIPELINE_PY, "--input-dir", str(inp), "--work-dir", str(wrk), "--output-dir", str(out), "--edits", str(wrk / "edits.json"))
            v = _run_cli(VALIDATE_PY, "--input-dir", str(inp), "--output-dir", str(out))
            self.assertEqual(v.returncode, 0, v.stdout)
            res2 = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res2["status"], "completed")
            self.assertIn("アテンションヘッド", res2["polished_text"])

    def test_05_dynamic_output_contract_and_docx_embedded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, wrk, out = t / "input", t / "work", t / "output"
            inp.mkdir()

            # Build a tiny valid .docx via stdlib zipfile
            docx_path = inp / "manuscript.docx"
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>In recent years, more and more studies explore catalyst stability at 300 K.</w:t></w:r></w:p></w:body>"
                "</w:document>"
            )
            with zipfile.ZipFile(docx_path, "w") as zf:
                zf.writestr("word/document.xml", doc_xml)

            (inp / "case.json").write_text(json.dumps({
                "case_id": "case-contract-05",
                "register": "abstract",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "status", "polished_text", "executive_summary"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "status": {"type": "string"},
                        "polished_text": {"type": "string"},
                        "executive_summary": {"type": "string"},
                    },
                    "required_files": ["polished.md", "changes.csv", "report.md"],
                },
            }), encoding="utf-8")

            _run_cli(PIPELINE_PY, "--input-dir", str(inp), "--work-dir", str(wrk), "--output-dir", str(out))
            # Before populating custom executive_summary, validator must reject
            v_before = _run_cli(VALIDATE_PY, "--input-dir", str(inp), "--output-dir", str(out))
            self.assertNotEqual(v_before.returncode, 0)

            (wrk / "edits.json").write_text(json.dumps({
                "sentence_edits": [
                    {
                        "sent_id": "S0001",
                        "revised": "Recent studies investigate catalyst stability at 300 K.",
                        "edit_type": "conciseness",
                        "rationale": "Removed abstract cliché filler while preserving temperature value and unit.",
                    }
                ],
                "extra_output_fields": {
                    "executive_summary": "Removed cliché filler in abstract opening; preserved 300 K.",
                },
            }), encoding="utf-8")

            _run_cli(PIPELINE_PY, "--input-dir", str(inp), "--work-dir", str(wrk), "--output-dir", str(out), "--edits", str(wrk / "edits.json"))
            v_after = _run_cli(VALIDATE_PY, "--input-dir", str(inp), "--output-dir", str(out))
            self.assertEqual(v_after.returncode, 0, v_after.stdout)
            self.assertTrue((out / "polished.md").exists())
            self.assertTrue((out / "changes.csv").exists())
            self.assertTrue((out / "report.md").exists())

    def test_06_empty_corrupted_and_truncated_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # Case A: empty/binary input
            inp_a, wrk_a, out_a = t / "in_a", t / "wk_a", t / "out_a"
            inp_a.mkdir()
            (inp_a / "case.json").write_text(json.dumps({"case_id": "case-empty-06a"}), encoding="utf-8")
            (inp_a / "corrupt.txt").write_bytes(b"\x00\x01\x02\x00binary")

            _run_cli(PIPELINE_PY, "--input-dir", str(inp_a), "--work-dir", str(wrk_a), "--output-dir", str(out_a))
            v_a = _run_cli(VALIDATE_PY, "--input-dir", str(inp_a), "--output-dir", str(out_a))
            self.assertEqual(v_a.returncode, 0, v_a.stdout)
            res_a = json.loads((out_a / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res_a["status"], "blocked")

            # Case B: truncated source
            inp_b, wrk_b, out_b = t / "in_b", t / "wk_b", t / "out_b"
            inp_b.mkdir()
            (inp_b / "case.json").write_text(json.dumps({"case_id": "case-trunc-06b", "register": "journal_article"}), encoding="utf-8")
            (inp_b / "partial.txt").write_text("The reaction proceeds slowly at 298 K [truncated]", encoding="utf-8")
            _run_cli(PIPELINE_PY, "--input-dir", str(inp_b), "--work-dir", str(wrk_b), "--output-dir", str(out_b))
            res_b = json.loads((out_b / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res_b["status"], "partial")
            self.assertTrue(any(u["code"] == "SOURCE_TRUNCATED" for u in res_b["uncertainty"]))

    def test_07_package_hygiene(self) -> None:
        files = []
        total_bytes = 0
        for root, dirs, filenames in os.walk(SKILL_ROOT):
            self.assertNotIn("__pycache__", dirs, f"__pycache__ found in {root}")
            for fn in filenames:
                p = Path(root) / fn
                self.assertFalse(p.is_symlink(), f"Symlink forbidden: {p}")
                self.assertIn(p.suffix.lower(), ALLOWED_EXTS, f"Disallowed extension: {p}")
                raw = p.read_bytes()
                self.assertNotIn(b"\x00", raw, f"Binary NUL bytes in {p}")
                raw.decode("utf-8")  # Must be strict UTF-8
                self.assertLessEqual(len(raw), 500 * 1024, f"File > 500KB: {p}")
                total_bytes += len(raw)
                files.append(p)

        self.assertLessEqual(len(files), 45, f"Too many files: {len(files)}")
        self.assertLess(total_bytes, int(1.8 * 1024 * 1024), f"Total size too large: {total_bytes}")

        # SKILL.md frontmatter & line count
        skill_lines = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(len(skill_lines), 90)
        self.assertLessEqual(len(skill_lines), 220)
        skill_txt = "\n".join(skill_lines)
        self.assertTrue(skill_txt.startswith("---\n"))
        self.assertRegex(skill_txt, r"(?m)^name:\s+\S+")
        self.assertRegex(skill_txt, r"(?m)^description:\s+\S+")

        # SUBMISSION.md exact three sections
        sub_txt = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        for sec in ("## 好任务", "## 好作品", "## 好效果"):
            self.assertIn(sec, sub_txt)

        # GITHUB_URL.txt exact line 1
        gurl = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0].strip()
        self.assertEqual(
            gurl,
            "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/product-arena-02-7051d92d",
        )


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(AcademicEditingSkillTests)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
