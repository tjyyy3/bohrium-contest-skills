#!/usr/bin/env python3
"""Comprehensive offline self-test suite and package hygiene audit for challenge-bace1c46."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PKG_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from common import (  # noqa: E402
    SECRET_PATTERNS,
    classify_study_type,
    load_scales,
    verify_quote_in_text,
)
from intake_corpus import run_intake  # noqa: E402
from render_markdown_report import render_markdown  # noqa: E402
from validate_output import validate_result  # noqa: E402

ALLOWED_EXTENSIONS = {
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".csv",
    ".tex",
    ".py",
    ".sh",
    ".js",
    ".html",
    ".css",
    ".svg",
}


class TestSkillPipeline(unittest.TestCase):
    def test_01_scales_and_classifier(self) -> None:
        scales = load_scales(PKG_ROOT)
        self.assertIn("scales", scales)
        for key in ("rct", "observational", "systematic_review", "diagnostic_benchmark", "general_empirical"):
            self.assertIn(key, scales["scales"])
            cats = {cp["category"] for cp in scales["scales"][key]["checkpoints"]}
            self.assertEqual(cats, {"研究设计", "证据充分性", "偏倚风险", "报告完整性"})

        self.assertEqual(
            classify_study_type("A double-blind randomized controlled trial with allocation concealment and CONSORT flow.")[
                "study_type"
            ],
            "rct",
        )
        self.assertEqual(
            classify_study_type("PRISMA systematic review and meta-analysis registered in PROSPERO with I^2 heterogeneity.")[
                "study_type"
            ],
            "systematic_review",
        )
        self.assertEqual(
            classify_study_type("Retrospective cohort study using STROBE guidelines and multivariable Cox regression for confounders.")[
                "study_type"
            ],
            "observational",
        )
        self.assertEqual(
            classify_study_type("Diagnostic accuracy benchmark evaluated on external validation test set with AUROC and ablation.")[
                "study_type"
            ],
            "diagnostic_benchmark",
        )

    def test_02_full_text_appraisal_and_markdown_render(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            inp.mkdir()
            out.mkdir()

            case_json = {
                "case_id": "case_rct_001",
                "research_question": "Efficacy and trial quality of Drug X randomized controlled trial",
                "output_contract": {
                    "case_id": "string",
                    "quality_appraisals": "array",
                    "status": "string",
                    "sources": "array",
                    "uncertainty": "array",
                },
            }
            (inp / "case.json").write_text(json.dumps(case_json), encoding="utf-8")
            (inp / "task.md").write_text("Evaluate the attached RCT manuscript.", encoding="utf-8")

            paper_txt = (
                "# Randomized Controlled Trial of Drug X vs Placebo\n\n"
                "## Abstract\n"
                "We conducted a double-blind randomized controlled trial enrolling n = 240 patients.\n\n"
                "## Methods\n"
                "Random sequence generation was performed using computer-generated permuted blocks of size 4, "
                "with central web-based allocation concealment. Participants, clinicians, and outcome assessors were blinded.\n"
                "A priori sample size calculation indicated 220 patients for 80% power at alpha = 0.05.\n"
                "Primary outcome was 90-day remission analyzed under intention-to-treat (ITT) with 95% CI.\n\n"
                "## Results\n"
                "Table 1: Baseline Characteristics\n"
                "| Variable | Drug X (n=120) | Placebo (n=120) |\n"
                "| Age (mean) | 54.2 | 53.9 |\n"
                "Dropout rate was 4.2% (5/120) vs 5.0% (6/120), registered at NCT01234567.\n\n"
                "## Declarations\n"
                "Approved by institutional ethics board; funded by National Science Foundation; no competing interests.\n"
            )
            (inp / "trial_paper.md").write_text(paper_txt, encoding="utf-8")

            summary = run_intake(inp / "case.json", inp / "task.md", inp, work)
            self.assertEqual(summary["case_id"], "case_rct_001")
            self.assertEqual(summary["documents_found"], 1)

            bundle = json.loads((work / "intake_bundle.json").read_text(encoding="utf-8"))
            self.assertEqual(bundle["preliminary_appraisals"][0]["detected_study_type"], "rct")
            self.assertEqual(bundle["documents"][0]["fulltext_status"], "full_text")

            draft = json.loads((work / "draft_result.json").read_text(encoding="utf-8"))
            # Refine draft into verified result.json
            draft["status"] = "completed"
            ap = draft["quality_appraisals"][0]
            ap["overall_grade"] = "high_quality_low_risk"
            ap["aggregation_rationale"] = "Full text available; all 4 dimensions supported with verbatim quotes; 0 critical bias risks."
            for row in ap["evaluation_table"]:
                if row["evidence_quote"]:
                    row["judgment"] = "Supported"
                    row["bias_or_risk_level"] = "未见迹象"
                    row["needs_human_review"] = False
                else:
                    row["judgment"] = "证据不足"
                    row["bias_or_risk_level"] = "证据不足"
                    row["needs_human_review"] = True

            res_path = out / "result.json"
            res_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")

            vrep = validate_result(res_path, inp / "case.json", work / "intake_bundle.json")
            self.assertTrue(vrep["ok"], msg=f"Validation failed: {vrep}")
            self.assertGreater(vrep["quote_checks"]["checked"], 0)
            self.assertEqual(vrep["quote_checks"]["unmatched"], 0)

            md = render_markdown(draft)
            self.assertIn("case_rct_001", md)
            self.assertIn("维度—判断—证据—等级", md)

    def test_03_abstract_only_abstention_enforcement(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            inp.mkdir()
            out.mkdir()

            (inp / "case.json").write_text(
                json.dumps({"case_id": "case_abs_002", "output_contract": ["case_id", "quality_appraisals", "status", "sources", "uncertainty"]}),
                encoding="utf-8",
            )
            (inp / "task.md").write_text("Appraise abstract-only paper.", encoding="utf-8")
            (inp / "abstract_only.json").write_text(
                json.dumps(
                    {
                        "title": "Pilot trial of intervention Y",
                        "abstract": "We randomly assigned 40 patients to intervention Y or control and observed improvement (p=0.04).",
                    }
                ),
                encoding="utf-8",
            )

            run_intake(inp / "case.json", inp / "task.md", inp, work)
            draft = json.loads((work / "draft_result.json").read_text(encoding="utf-8"))
            self.assertEqual(draft["quality_appraisals"][0]["fulltext_status"], "abstract_only")
            self.assertEqual(draft["quality_appraisals"][0]["overall_grade"], "indeterminate_insufficient_evidence")

            # Overclaim should be caught by validator
            bad = json.loads(json.dumps(draft))
            bad["status"] = "completed"
            bad["quality_appraisals"][0]["overall_grade"] = "high_quality_low_risk"
            for row in bad["quality_appraisals"][0]["evaluation_table"]:
                row["judgment"] = "Supported"
                row["bias_or_risk_level"] = "未见迹象"
                if not row["evidence_quote"]:
                    row["evidence_quote"] = "We randomly assigned 40 patients"

            bad_path = out / "bad_result.json"
            bad_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            vbad = validate_result(bad_path, inp / "case.json", work / "intake_bundle.json")
            self.assertFalse(vbad["ok"])
            self.assertTrue(any("high_quality_low_risk" in e for e in vbad["errors"]))

    def test_04_crossref_europepmc_refgraph_and_import_states(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "input"
            work = root / "work"
            inp.mkdir()

            (inp / "case.json").write_text(
                json.dumps(
                    {
                        "case_id": "case_search_003",
                        "research_question": "transformer protein folding benchmark external validation",
                        "incremental_state": {
                            "batch_id": "batch_2026_12",
                            "imported_ids": ["10.1000/alpha"],
                            "pending_ids": ["10.1000/beta"],
                            "failed_ids": ["10.1000/gamma"],
                        },
                        "output_contract": {
                            "type": "object",
                            "properties": {
                                "case_id": {"type": "string"},
                                "retrieval_candidates": {"type": "array"},
                                "reference_graph": {"type": "object"},
                                "import_state_summary": {"type": "object"},
                                "metadata_conflicts": {"type": "array"},
                                "status": {"type": "string"},
                                "sources": {"type": "array"},
                                "uncertainty": {"type": "array"},
                            },
                            "required": ["case_id", "retrieval_candidates", "reference_graph", "status", "sources", "uncertainty"],
                        },
                    }
                ),
                encoding="utf-8",
            )
            (inp / "task.md").write_text("Screen local Crossref and EuropePMC records.", encoding="utf-8")

            crossref = {
                "message": {
                    "items": [
                        {
                            "DOI": "10.1000/alpha",
                            "title": ["Protein folding benchmark with external validation"],
                            "published-print": {"date-parts": [[2024]]},
                            "abstract": "<jats:p>We benchmarked transformer folding models on held-out external validation sets.</jats:p>",
                            "reference": [
                                {"DOI": "10.1000/beta", "article-title": "Baseline folding model"},
                                {"DOI": "10.1000/unfetched_ext", "article-title": "External citation not in local corpus"},
                            ],
                        }
                    ]
                }
            }
            epmc = {
                "resultList": {
                    "result": [
                        {
                            "doi": "10.1000/alpha",
                            "pmid": "39000001",
                            "title": "Protein folding benchmark with external validation",
                            "pubYear": "2025",  # deliberate year conflict with Crossref 2024
                            "abstractText": "We benchmarked transformer folding models on held-out external validation sets.",
                            "isOpenAccess": "Y",
                        },
                        {
                            "doi": "10.1000/beta",
                            "pmid": "39000002",
                            "title": "Baseline folding model",
                            "pubYear": "2023",
                            "abstractText": "Early baseline architecture for protein structure prediction.",
                            "import_state": "pending",
                            "isOpenAccess": "N",
                        },
                    ]
                }
            }
            (inp / "crossref.json").write_text(json.dumps(crossref), encoding="utf-8")
            (inp / "epmc.json").write_text(json.dumps(epmc), encoding="utf-8")

            summary = run_intake(inp / "case.json", inp / "task.md", inp, work)
            self.assertEqual(summary["documents_found"], 2)  # deduplicated 10.1000/alpha
            self.assertEqual(summary["conflicts"], 1)  # 2024 vs 2025

            bundle = json.loads((work / "intake_bundle.json").read_text(encoding="utf-8"))
            rg = bundle["reference_graph"]
            self.assertEqual(rg["in_corpus_nodes"], 2)
            self.assertEqual(rg["unresolved_external_refs"], 1)
            resolutions = {e["resolution"] for e in rg["edges"]}
            self.assertIn("resolved_in_corpus", resolutions)
            self.assertIn("external_unfetched", resolutions)

            draft = json.loads((work / "draft_result.json").read_text(encoding="utf-8"))
            self.assertFalse(draft["search_scope"]["live_remote_coverage"])
            self.assertEqual(draft["import_state_summary"]["pending"], 1)

    def test_05_adversarial_validation_and_malformed_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            inp.mkdir()
            out.mkdir()

            # Malformed case.json and missing task.md should not crash intake
            (inp / "case.json").write_text("{broken json", encoding="utf-8")
            (inp / "empty.txt").write_text("", encoding="utf-8")
            # Dynamic XML + RIS + BIB + CSV fixtures inside tempdir
            (inp / "pubmed_sample.xml").write_text(
                "<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>12345</PMID>"
                "<Article><ArticleTitle>Sample XML Study</ArticleTitle>"
                "<Abstract><AbstractText>Cohort analysis with n = 500 participants and multivariable adjustment.</AbstractText></Abstract>"
                "</Article></MedlineCitation></PubmedArticle></PubmedArticleSet>",
                encoding="utf-8",
            )
            (inp / "refs.ris").write_text("TY  - JOUR\nTI  - RIS Paper\nPY  - 2022\nDO  - 10.1000/ris1\nER  -\n", encoding="utf-8")
            (inp / "refs.bib").write_text("@article{k1, title={Bib Paper}, year={2021}, doi={10.1000/bib1}}\n", encoding="utf-8")
            (inp / "table.csv").write_text("title,doi,abstract\nCSV Study,10.1000/csv1,Cross-sectional survey of 300 clinicians.\n", encoding="utf-8")

            summary = run_intake(inp / "case.json", inp / "missing_task.md", inp, work)
            self.assertGreaterEqual(summary["documents_found"], 4)
            self.assertGreater(summary["warnings"], 0)

            # Adversarial validator checks: NaN, secret leak, fabricated quote, live_remote_coverage=True
            case_valid = root / "valid_case.json"
            case_valid.write_text(json.dumps({"case_id": "adv_1", "output_contract": ["case_id", "quality_appraisals", "status", "sources", "uncertainty"]}), encoding="utf-8")
            adv_res = {
                "case_id": "adv_1",
                "status": "completed",
                "sources": ["local"],
                "uncertainty": [],
                "search_scope": {"live_remote_coverage": True},
                "quality_appraisals": [
                    {
                        "doc_id": "DOC_001",
                        "overall_grade": "moderate_quality_some_concerns",
                        "evaluation_table": [
                            {
                                "checkpoint_id": "OBS-SD-01",
                                "dimension": "研究设计",
                                "judgment": "Supported",
                                "bias_or_risk_level": "未见迹象",
                                "evidence_quote": "This completely fabricated quote never existed in the source document.",
                                "evidence_location": {"source_path": str(inp / "pubmed_sample.xml")},
                            }
                        ],
                    }
                ],
                "bad_metric": float("nan"),
                "leaked_token": "sk-" + "1234567890abcdef1234567890",
            }
            adv_path = out / "adv.json"
            adv_path.write_text(json.dumps(adv_res), encoding="utf-8")
            vadv = validate_result(adv_path, case_valid, work / "intake_bundle.json")
            self.assertFalse(vadv["ok"])
            joined = "\n".join(vadv["errors"])
            self.assertIn("Non-finite", joined)
            self.assertIn("credential", joined)
            self.assertIn("live_remote_coverage", joined)
            self.assertIn("Ungrounded quote", joined)

    def test_06_pdf_hyphen_quote_matching_and_cli_from_arbitrary_cwd(self) -> None:
        raw = "Random sequence was generated using computer-\nbased block randomization."
        res = verify_quote_in_text("Random sequence was generated using computerbased block randomization.", raw)
        self.assertTrue(res["matched"])

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            cwd_other = root / "arbitrary_cwd"
            inp.mkdir()
            work.mkdir()
            out.mkdir()
            cwd_other.mkdir()

            (inp / "case.json").write_text(
                json.dumps({"case_id": "cli_test", "output_contract": ["case_id", "status", "sources", "uncertainty"]}),
                encoding="utf-8",
            )
            (inp / "task.md").write_text("Test CLI path independence.", encoding="utf-8")
            (inp / "doc.txt").write_text("Cohort study with n = 150 patients followed for 24 months and multivariable adjustment.", encoding="utf-8")

            proc1 = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(SCRIPTS_DIR / "intake_corpus.py"),
                    "--case",
                    str(inp / "case.json"),
                    "--task",
                    str(inp / "task.md"),
                    "--input-dir",
                    str(inp),
                    "--out-dir",
                    str(work),
                ],
                cwd=str(cwd_other),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc1.returncode, 0, msg=proc1.stderr)

            draft = json.loads((work / "draft_result.json").read_text(encoding="utf-8"))
            draft["status"] = "completed"
            for row in draft["quality_appraisals"][0]["evaluation_table"]:
                if row["evidence_quote"]:
                    row["judgment"] = "Supported"
                    row["bias_or_risk_level"] = "未见迹象"
                else:
                    row["judgment"] = "证据不足"
                    row["bias_or_risk_level"] = "证据不足"
            (out / "result.json").write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")

            proc2 = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(SCRIPTS_DIR / "validate_output.py"),
                    "--case",
                    str(inp / "case.json"),
                    "--result",
                    str(out / "result.json"),
                    "--intake",
                    str(work / "intake_bundle.json"),
                ],
                cwd=str(cwd_other),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc2.returncode, 0, msg=proc2.stdout + proc2.stderr)

    def test_07_package_hygiene_and_submission_contract(self) -> None:
        all_files = []
        total_bytes = 0
        for root, dirs, files in os.walk(PKG_ROOT):
            self.assertNotIn("__pycache__", dirs, msg=f"__pycache__ found under {root}")
            for d in dirs:
                dp = Path(root) / d
                self.assertFalse(dp.is_symlink(), msg=f"Symlink dir found: {dp}")
            for fn in files:
                fp = Path(root) / fn
                self.assertFalse(fp.is_symlink(), msg=f"Symlink file found: {fp}")
                self.assertIn(fp.suffix.lower(), ALLOWED_EXTENSIONS, msg=f"Disallowed extension: {fp}")
                sz = fp.stat().st_size
                self.assertLess(sz, 500_000, msg=f"File exceeds 500KB: {fp}")
                total_bytes += sz
                raw_bytes = fp.read_bytes()
                self.assertNotIn(b"\x00", raw_bytes, msg=f"Binary null byte in {fp}")
                txt = raw_bytes.decode("utf-8")
                for pat in SECRET_PATTERNS:
                    self.assertIsNone(pat.search(txt), msg=f"Secret pattern matched in {fp}")
                all_files.append(fp)

        self.assertLessEqual(len(all_files), 45)
        self.assertLess(total_bytes, 1_800_000)

        skill_md = (PKG_ROOT / "SKILL.md").read_text(encoding="utf-8")
        lines = skill_md.splitlines()
        self.assertGreaterEqual(len(lines), 120)
        self.assertLessEqual(len(lines), 200)
        self.assertTrue(skill_md.startswith("---\n"))
        self.assertIn("name:", lines[1] + "\n" + lines[2])
        self.assertIn("description:", "\n".join(lines[1:6]))
        self.assertIn("/skills/weekly-skill/scripts/intake_corpus.py", skill_md)
        self.assertIn("/skills/weekly-skill/scripts/validate_output.py", skill_md)

        sub_md = (PKG_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        for sec in ("## 好任务", "## 好作品", "## 好效果"):
            self.assertIn(sec, sub_md)

        gh = (PKG_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0].strip()
        self.assertEqual(gh, "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-bace1c46")


if __name__ == "__main__":
    unittest.main(verbosity=2)
