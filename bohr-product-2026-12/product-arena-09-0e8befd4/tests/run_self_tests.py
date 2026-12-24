#!/usr/bin/env python3
"""Comprehensive offline self-test suite for nanopub-evidence-grounder.

Covers normal multi-format workflows, adversarial quality/grounding traps,
dynamic PDF/scanned/encrypted/malformed edge cases inside TemporaryDirectory(),
dynamic output_contract variants, and strict Harbor package-hygiene checks.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from build_nanopubs import build_nanopublications  # noqa: E402
from common import load_json  # noqa: E402
from prepare_case import prepare_case  # noqa: E402
from validate_output import validate_result  # noqa: E402

ALLOWED_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}


def make_minimal_pdf(text_lines: list[str], encrypted: bool = False, image_only: bool = False) -> bytes:
    """Create a minimal syntactically valid PDF in memory for offline edge-case testing."""
    if encrypted:
        try:
            import fitz  # type: ignore

            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 72), "\n".join(text_lines or ["Protected text"]))
            return doc.tobytes(
                encryption=fitz.PDF_ENCRYPT_AES_256,
                user_pw="secret",
                owner_pw="owner",
            )
        except ImportError:
            pass

    if image_only:
        stream_data = b"q 100 0 0 100 50 600 cm /Im0 Do Q"
        page_res = b" /Resources << /XObject << /Im0 5 0 R >> >>"
        extra_obj = b"5 0 obj\n<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\nstream\n\x80\nendstream\nendobj\n"
    else:
        ops = ["BT", "/F1 12 Tf", "50 750 Td"]
        for i, ln in enumerate(text_lines):
            esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            if i > 0:
                ops.append("0 -18 Td")
            ops.append(f"({esc}) Tj")
        ops.append("ET")
        stream_data = "\n".join(ops).encode("latin-1")
        page_res = b""
        extra_obj = b""

    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792]" + page_res + b" /Contents 4 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Length " + str(len(stream_data)).encode("ascii") + b" >>\nstream\n" + stream_data + b"\nendstream\nendobj\n",
    ]
    if extra_obj:
        objs.append(extra_obj)
    if encrypted:
        pad = b"(" + b"A" * 32 + b")"
        objs.append(
            b"6 0 obj\n<< /Filter /Standard /V 1 /R 2 /O " + pad + b" /U " + pad + b" /P -4 >>\nendobj\n"
        )

    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    trailer_enc = " /Encrypt 6 0 R" if encrypted else ""
    buf.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R{trailer_enc} >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


class TestNanopubSkill(unittest.TestCase):
    def test_01_normal_multiformat_cli_and_metadata_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            inp.mkdir()
            work.mkdir()
            out.mkdir()

            case_obj = {
                "case_id": "case-normal-01",
                "title": "Primary Catalyst Study",
                "doi": "10.1000/primary.2025",
                "authors": ["L. Zhang"],
                "year": 2025,
                "questions": ["How does Cu3Ni compare to Cu for ethylene Faradaic efficiency?"],
                "output_contract": {
                    "required_fields": [
                        "case_id", "status", "nanopublications", "answers",
                        "conflicts", "quality_audit", "sources", "uncertainty",
                        "change_records", "summary",
                    ]
                },
            }
            (inp / "case.json").write_text(json.dumps(case_obj), encoding="utf-8")
            (inp / "task.md").write_text("Extract atomic nanopublications and answer the comparison question.", encoding="utf-8")

            paper1 = {
                "title": "Primary Catalyst Study",
                "authors": ["L. Zhang"],
                "year": 2025,
                "doi": "10.1000/primary.2025",
                "paragraphs": [
                    {
                        "paragraph_id": "p1_sec2",
                        "section": "Results",
                        "page": 2,
                        "text": "Cu3Ni alloy increased ethylene Faradaic efficiency to 74.2% at -1.05 V vs. RHE, while suppressing H2 evolution to 11.5%.",
                    },
                    {
                        "paragraph_id": "p1_sec3",
                        "section": "Discussion",
                        "page": 3,
                        "text": "Kim et al. (2022) previously reported that oxide-derived Cu stabilizes *CO intermediates.",
                    },
                ],
            }
            (inp / "primary_paper.json").write_text(json.dumps(paper1), encoding="utf-8")

            paper2_md = (
                "# Independent Electrolyte Benchmark\n\n"
                "DOI: 10.1000/secondary.2024\n\n"
                "## Results\n\n"
                "Raising temperature to 55 C reduced ethylene Faradaic efficiency on Cu3Ni to 48.6%.\n"
            )
            (inp / "secondary_paper.md").write_text(paper2_md, encoding="utf-8")

            # Run CLI commands from work directory to verify path-independence
            cmd1 = [
                sys.executable, "-B", "-X", "utf8",
                str(SCRIPTS_DIR / "prepare_case.py"),
                "--case", str(inp / "case.json"),
                "--task", str(inp / "task.md"),
                "--out-dir", str(work),
            ]
            r1 = subprocess.run(cmd1, cwd=str(work), capture_output=True, text=True, check=True)
            prep_summary = json.loads(r1.stdout)
            self.assertEqual(prep_summary["case_id"], "case-normal-01")
            self.assertEqual(prep_summary["source_count"], 2)

            draft = {
                "answers": [
                    {
                        "question_id": "q1",
                        "answer": "Cu3Ni increased ethylene Faradaic efficiency to 74.2% at -1.05 V vs. RHE.",
                        "confidence": "high",
                    }
                ],
                "nanopublications": [
                    {
                        "assertion": {
                            "statement": "Cu3Ni alloy increases ethylene Faradaic efficiency to 74.2%.",
                            "subject": "Cu3Ni alloy",
                            "predicate": "increases",
                            "object": "ethylene Faradaic efficiency (74.2%)",
                            "conditions": "-1.05 V vs. RHE",
                            "quantitative_value": "74.2%",
                        },
                        "provenance": {
                            "evidence_type": "direct_finding",
                            "evidence_quote": "Cu3Ni alloy increased ethylene Faradaic efficiency to 74.2% at -1.05 V vs. RHE",
                            "locator": {"source_id": "primary_paper", "paragraph_id": "p1_sec2", "page": 2},
                            "confidence": "high",
                        },
                    },
                    {
                        # Deliberately provide wrong paragraph_id to test anchor_recovered
                        "assertion": {
                            "statement": "Cu3Ni alloy suppresses H2 evolution to 11.5%.",
                            "subject": "Cu3Ni alloy",
                            "predicate": "decreases",
                            "object": "H2 evolution (11.5%)",
                            "conditions": "-1.05 V vs. RHE",
                            "quantitative_value": "11.5%",
                        },
                        "provenance": {
                            "evidence_type": "direct_finding",
                            "evidence_quote": "suppressing H2 evolution to 11.5%.",
                            "locator": {"source_id": "primary_paper", "paragraph_id": "wrong_pid"},
                            "confidence": "high",
                        },
                    },
                    {
                        # Duplicate of claim 1 to test deduplication
                        "assertion": {
                            "statement": "Cu3Ni alloy increases ethylene Faradaic efficiency to 74.2%.",
                            "subject": "Cu3Ni alloy",
                            "predicate": "increases",
                            "object": "ethylene Faradaic efficiency (74.2%)",
                            "conditions": "-1.05 V vs. RHE",
                        },
                        "provenance": {
                            "evidence_type": "direct_finding",
                            "evidence_quote": "Cu3Ni alloy increased ethylene Faradaic efficiency to 74.2% at -1.05 V vs. RHE",
                            "locator": {"source_id": "primary_paper", "paragraph_id": "p1_sec2"},
                        },
                    },
                    {
                        "assertion": {
                            "statement": "Elevated temperature (55 C) decreases ethylene Faradaic efficiency on Cu3Ni.",
                            "subject": "temperature 55 C",
                            "predicate": "reduces",
                            "object": "ethylene Faradaic efficiency on Cu3Ni (48.6%)",
                            "conditions": "55 C",
                            "quantitative_value": "48.6%",
                        },
                        "provenance": {
                            "evidence_type": "direct_finding",
                            "evidence_quote": "Raising temperature to 55 C reduced ethylene Faradaic efficiency on Cu3Ni to 48.6%.",
                            "locator": {"source_id": "secondary_paper"},
                            "confidence": "high",
                        },
                    },
                ],
            }
            (work / "draft_nanopubs.json").write_text(json.dumps(draft), encoding="utf-8")

            cmd2 = [
                sys.executable, "-B", "-X", "utf8",
                str(SCRIPTS_DIR / "build_nanopubs.py"),
                "--case", str(inp / "case.json"),
                "--prepared", str(work / "prepared_case.json"),
                "--draft", str(work / "draft_nanopubs.json"),
                "--out-dir", str(out),
            ]
            r2 = subprocess.run(cmd2, cwd=str(work), capture_output=True, text=True, check=True)
            val = json.loads(r2.stdout)
            self.assertTrue(val["valid"], val)
            self.assertEqual(val["status"], "completed")
            # 4 inputs minus 1 duplicate = 3 nanopublications
            self.assertEqual(val["nanopub_count"], 3)

            res = load_json(out / "result.json")
            self.assertEqual(res["nanopublications"][1]["provenance"]["quote_verification"], "anchor_recovered")
            self.assertEqual(res["nanopublications"][1]["provenance"]["locator"]["paragraph_id"], "p1_sec2")
            # Predicate alias 'reduces' -> canonical 'decreases'
            self.assertEqual(res["nanopublications"][2]["assertion"]["predicate"], "decreases")
            # Root DOI must NOT leak onto secondary_paper
            self.assertEqual(res["nanopublications"][2]["pubinfo"]["doi"], "10.1000/secondary.2024")
            self.assertTrue((out / "audit_report.md").exists())
            self.assertTrue((out / "nanopublications.json").exists())

    def test_02_adversarial_audit_traps_and_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            inp.mkdir()
            work.mkdir()
            out.mkdir()

            (inp / "case.json").write_text(json.dumps({"case_id": "case-adversarial"}), encoding="utf-8")
            (inp / "paper.md").write_text(
                "# Study\n\n"
                "Stirring speed did not significantly increase yield.\n\n"
                "Smith et al. (2020) previously reported that catalyst X binds CO.\n\n"
                "Trial A showed additive M increases activity in flow cells.\n\n"
                "Trial B showed additive M decreases activity in flow cells.\n",
                encoding="utf-8",
            )
            prepare_case(inp / "case.json", None, work)

            draft = {
                "status": "completed",
                "nanopublications": [
                    {
                        # Trap 1: Fabricated quote not in paper
                        "assertion": {
                            "statement": "Catalyst Y gives 99% yield.",
                            "subject": "Catalyst Y",
                            "predicate": "increases",
                            "object": "yield",
                        },
                        "provenance": {
                            "evidence_type": "direct_finding",
                            "evidence_quote": "This completely fabricated quote does not exist anywhere in the paper.",
                            "locator": {"source_id": "paper"},
                        },
                    },
                    {
                        # Trap 2: Negated quote + positive assertion
                        "assertion": {
                            "statement": "Stirring speed increases yield.",
                            "subject": "stirring speed",
                            "predicate": "increases",
                            "object": "yield",
                        },
                        "provenance": {
                            "evidence_type": "direct_finding",
                            "evidence_quote": "Stirring speed did not significantly increase yield.",
                            "locator": {"source_id": "paper"},
                        },
                    },
                    {
                        # Trap 3: Cited prior work mislabeled as direct_finding + overbroad compound cue
                        "assertion": {
                            "statement": "Catalyst X binds CO; whereas catalyst Z fails to bind CO and degrades rapidly.",
                            "subject": "Catalyst X",
                            "predicate": "binds_to",
                            "object": "CO",
                        },
                        "provenance": {
                            "evidence_type": "direct_finding",
                            "evidence_quote": "Smith et al. (2020) previously reported that catalyst X binds CO.",
                            "locator": {"source_id": "paper"},
                        },
                    },
                    {
                        # Trap 4a & 4b: Cross-assertion conflict (increases vs decreases)
                        "assertion": {
                            "statement": "Additive M increases activity.",
                            "subject": "additive M",
                            "predicate": "increases",
                            "object": "activity",
                        },
                        "provenance": {
                            "evidence_type": "direct_finding",
                            "evidence_quote": "Trial A showed additive M increases activity in flow cells.",
                            "locator": {"source_id": "paper"},
                        },
                    },
                    {
                        "assertion": {
                            "statement": "Additive M decreases activity.",
                            "subject": "additive M",
                            "predicate": "decreases",
                            "object": "activity",
                        },
                        "provenance": {
                            "evidence_type": "direct_finding",
                            "evidence_quote": "Trial B showed additive M decreases activity in flow cells.",
                            "locator": {"source_id": "paper"},
                        },
                    },
                    {
                        # Honest unreported boundary
                        "assertion": {
                            "statement": "Long-term stability beyond 100 h is not reported.",
                            "subject": "long-term stability",
                            "predicate": "has_property",
                            "object": "not_reported",
                        },
                        "provenance": {
                            "evidence_type": "unreported_or_unverifiable",
                            "evidence_quote": "not_reported",
                            "locator": {"source_id": "paper"},
                        },
                    },
                ],
            }
            (work / "draft.json").write_text(json.dumps(draft), encoding="utf-8")
            report = build_nanopublications(inp / "case.json", work / "prepared_case.json", work / "draft.json", out)
            self.assertTrue(report["valid"])
            res = load_json(out / "result.json")
            # Status must downgrade from 'completed' to 'partial'
            self.assertEqual(res["status"], "partial")
            self.assertIn("evidence_not_found", res["nanopublications"][0]["audit"]["errors"])
            self.assertEqual(res["nanopublications"][0]["provenance"]["confidence"], "undetermined")
            self.assertIn(
                "polarity_conflict_negated_quote_with_positive_assertion",
                res["nanopublications"][1]["audit"]["errors"],
            )
            self.assertIn(
                "possible_cited_prior_work_mislabeled_as_direct",
                res["nanopublications"][2]["audit"]["warnings"],
            )
            self.assertIn(
                "compound_clause_cue_detected",
                res["nanopublications"][2]["audit"]["warnings"],
            )
            self.assertEqual(len(res["conflicts"]), 1)
            self.assertEqual(res["nanopublications"][5]["provenance"]["quote_verification"], "skipped_non_text")

    def test_03_pdf_text_scanned_encrypted_and_malformed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 3a. Valid minimal text PDF
            d1 = root / "valid_pdf"
            d1.mkdir()
            (d1 / "case.json").write_text(json.dumps({"case_id": "pdf-valid"}), encoding="utf-8")
            (d1 / "sample.pdf").write_bytes(make_minimal_pdf(["Copper catalyst improves selectivity to 80%."]))
            p1 = prepare_case(d1 / "case.json", None, d1 / "work")
            self.assertEqual(p1["sources"][0]["source_status"], "ok")
            self.assertTrue(any("Copper catalyst" in u["text"] for u in p1["units"]))

            # 3b. Scanned image-only PDF
            d2 = root / "scanned_pdf"
            d2.mkdir()
            (d2 / "case.json").write_text(json.dumps({"case_id": "pdf-scanned"}), encoding="utf-8")
            (d2 / "scan.pdf").write_bytes(make_minimal_pdf([], image_only=True))
            p2 = prepare_case(d2 / "case.json", None, d2 / "work")
            self.assertEqual(p2["sources"][0]["source_status"], "scanned_no_text_layer")
            self.assertEqual(p2["status"], "partial")
            r2 = build_nanopublications(d2 / "case.json", d2 / "work" / "prepared_case.json", None, d2 / "out")
            self.assertTrue(r2["valid"])

            # 3c. Encrypted PDF
            d3 = root / "enc_pdf"
            d3.mkdir()
            (d3 / "case.json").write_text(json.dumps({"case_id": "pdf-enc"}), encoding="utf-8")
            (d3 / "secret.pdf").write_bytes(make_minimal_pdf(["Hidden"], encrypted=True))
            p3 = prepare_case(d3 / "case.json", None, d3 / "work")
            self.assertEqual(p3["sources"][0]["source_status"], "refused")
            r3 = build_nanopublications(d3 / "case.json", d3 / "work" / "prepared_case.json", None, d3 / "out")
            self.assertEqual(r3["status"], "refused")
            self.assertTrue(r3["valid"])

            # 3d. Empty 0-byte PDF + malformed case.json
            d4 = root / "bad_inputs"
            d4.mkdir()
            (d4 / "case.json").write_text("{broken json", encoding="utf-8")
            p4 = prepare_case(d4 / "case.json", None, d4 / "work")
            self.assertEqual(p4["status"], "failed")
            (d4 / "case2.json").write_text(json.dumps({"case_id": "empty-pdf"}), encoding="utf-8")
            (d4 / "empty.pdf").write_bytes(b"")
            p5 = prepare_case(d4 / "case2.json", None, d4 / "work2")
            self.assertEqual(p5["status"], "failed")

    def test_04_dynamic_output_contract_and_validator_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            inp.mkdir()
            work.mkdir()
            out.mkdir()

            case_obj = {
                "case_id": "contract-schema-props",
                "papers": [
                    {"id": "p_a", "title": "Paper A", "text": "Graphene increases thermal conductivity."},
                    {"id": "p_b", "title": "Paper B", "text": "Oxidation decreases thermal conductivity."},
                ],
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "status", "assertions", "evidence", "custom_metric_note"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "status": {"type": "string"},
                        "assertions": {"type": "array"},
                        "evidence": {"type": "array"},
                        "custom_metric_note": {"type": "string"},
                    },
                },
            }
            (inp / "case.json").write_text(json.dumps(case_obj), encoding="utf-8")
            prep = prepare_case(inp / "case.json", None, work)
            self.assertEqual(len(prep["sources"]), 2)

            draft = {
                "nanopublications": [
                    {
                        "assertion": {
                            "statement": "Graphene increases thermal conductivity.",
                            "subject": "Graphene",
                            "predicate": "increases",
                            "object": "thermal conductivity",
                        },
                        "provenance": {
                            "evidence_type": "direct_finding",
                            "evidence_quote": "Graphene increases thermal conductivity.",
                            "locator": {"source_id": "p_a"},
                        },
                    }
                ]
            }
            (work / "draft.json").write_text(json.dumps(draft), encoding="utf-8")
            rep = build_nanopublications(inp / "case.json", work / "prepared_case.json", work / "draft.json", out)
            self.assertTrue(rep["valid"], rep)
            res = load_json(out / "result.json")
            self.assertIn("assertions", res)
            self.assertIn("evidence", res)
            self.assertEqual(res["custom_metric_note"], "not_reported")

            # Validator must reject TODO placeholders & NaN
            bad_res = dict(res)
            bad_res["summary"] = "TODO finish later"
            (out / "bad_result.json").write_text(json.dumps(bad_res), encoding="utf-8")
            bad_rep = validate_result(inp / "case.json", out / "bad_result.json")
            self.assertFalse(bad_rep["valid"])

            nan_path = out / "nan_result.json"
            nan_path.write_text('{"case_id": "contract-schema-props", "status": "completed", "x": NaN}', encoding="utf-8")
            nan_rep = validate_result(inp / "case.json", nan_path)
            self.assertFalse(nan_rep["valid"])

    def test_05_reference_assets_and_package_hygiene(self) -> None:
        # 5a. Benchmark sample has 20 assertions and is_example=true
        bench = load_json(SKILL_ROOT / "references" / "benchmark_assertions_sample.json")
        self.assertTrue(bench.get("is_example"))
        self.assertEqual(len(bench["assertions"]), 20)

        # 5b. SKILL.md frontmatter & crisp length
        skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        lines = skill_text.splitlines()
        self.assertGreaterEqual(len(lines), 100)
        self.assertLessEqual(len(lines), 190)
        self.assertTrue(skill_text.startswith("---\nname: "))
        self.assertIn("\ndescription:", skill_text)

        # 5c. SUBMISSION.md & GITHUB_URL.txt
        sub_text = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        for heading in ("好任务", "好作品", "好效果"):
            self.assertIn(heading, sub_text)
        gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            gh_lines[0].strip(),
            "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/product-arena-09-0e8befd4",
        )

        # 5d. Strict Harbor preflight hygiene: extension whitelist, <=45 files, <1.8 MB, no __pycache__, no symlinks, valid UTF-8, no secrets
        files = [p for p in SKILL_ROOT.rglob("*") if p.is_file()]
        self.assertLessEqual(len(files), 45)
        total_bytes = sum(p.stat().st_size for p in files)
        self.assertLess(total_bytes, 1_800_000)
        secret_re = re.compile(r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,})")
        for p in files:
            self.assertFalse(p.is_symlink(), f"Symlink forbidden: {p}")
            self.assertNotIn("__pycache__", p.parts, f"__pycache__ forbidden: {p}")
            self.assertIn(p.suffix.lower(), ALLOWED_EXTS, f"Disallowed extension: {p}")
            raw = p.read_bytes()
            self.assertNotIn(b"\x00", raw, f"Binary null byte in {p}")
            txt = raw.decode("utf-8")
            self.assertIsNone(secret_re.search(txt), f"Possible secret in {p}")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestNanopubSkill)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
