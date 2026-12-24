#!/usr/bin/env python3
"""Controlled A/B benchmark on synthetic realistic research library fixtures.

NOTE: These fixtures are strictly local synthetic validation batches designed to
measure objective engineering gains against a transparent naive filename-only
baseline under identical inputs. They are NOT official platform test cases.

Usage: python -B -X utf8 tests/run_benchmark.py [--json]
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import filelib  # noqa: E402
import validate_output  # noqa: E402


def write(p, data):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        p.write_bytes(data)
    else:
        p.write_text(data, encoding="utf-8")


def make_pdf(title, author, year, doi):
    return (
        "%PDF-1.4\n"
        "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        "3 0 obj << /Type /Page /Parent 2 0 R /Contents 4 0 R >> endobj\n"
        f"4 0 obj << /Length 90 >> stream\nBT ({title} DOI: {doi} {year}) Tj ET\nendstream endobj\n"
        f"5 0 obj << /Title ({title}) /Author ({author}) /CreationDate (D:{year}0601000000Z) >> endobj\n"
        "%%EOF\n"
    ).encode("utf-8")


def run_naive_baseline(root, out_dir):
    """Naive filename-only baseline typical of an unassisted basic Agent script:
    - Deduplicates by basename only (misses renamed copies, falsely treats same-name diff-content as duplicate/overwrite)
    - Overwrites destination on filename collision
    - Guesses year/project from filename only (zero PDF/Bib/RIS/frontmatter/companion metadata extraction)
    - Strips any trailing digits for versions (falsely chains sample_01/sample_02) and sorts purely by mtime
    - Performs no broken-link audit, no archive hash verification, no provenance ledger.
    """
    root, out_dir = Path(root), Path(out_dir)
    org = out_dir / "organized"
    org.mkdir(parents=True, exist_ok=True)
    files = []
    for dp, dns, fns in os.walk(root):  # silent onerror
        for fn in sorted(fns):
            full = Path(dp) / fn
            rel = str(full.relative_to(root)).replace("\\", "/")
            st = full.stat()
            files.append({"path": rel, "name": fn, "size": st.st_size, "mtime": st.st_mtime, "abs": full})

    # Naive dedupe by filename
    by_name = {}
    for f in files:
        by_name.setdefault(f["name"], []).append(f)
    naive_dupes = {k: [x["path"] for x in v] for k, v in by_name.items() if len(v) > 1}

    # Naive copy by ext -> overwrites collisions!
    overwrites = 0
    written_targets = {}
    for f in files:
        ext = Path(f["name"]).suffix.lstrip(".") or "other"
        dst = org / ext / f["name"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            # Check if content actually differed -> real data loss!
            if hashlib.sha256(dst.read_bytes()).hexdigest() != hashlib.sha256(f["abs"].read_bytes()).hexdigest():
                overwrites += 1
        shutil.copy2(f["abs"], dst)
        written_targets[str(dst.relative_to(org)).replace("\\", "/")] = hashlib.sha256(dst.read_bytes()).hexdigest()

    # Naive version grouping: strips ANY trailing digits, sorts by mtime
    buckets = {}
    for f in files:
        stem = Path(f["name"]).stem
        base = re.sub(r"[_\-\s]*(?:v|ver|rev)?\d+$", "", stem, flags=re.I).casefold()
        buckets.setdefault(base, []).append(f)
    naive_chains = []
    for base, items in buckets.items():
        if len(items) >= 2:
            items.sort(key=lambda x: (x["mtime"], x["path"]))
            naive_chains.append({"base": base, "versions": [x["path"] for x in items], "latest": items[-1]["path"]})

    return {
        "files_scanned": len(files),
        "naive_dupe_groups": naive_dupes,
        "overwrites_data_loss": overwrites,
        "metadata_fields_extracted_from_content": 0,
        "naive_chains": naive_chains,
        "broken_links_found": 0,
        "malformed_diagnostics_found": 0,
        "archive_verified": False,
    }


def build_batch_a(root):
    """Batch A: Multi-format Literature & Manuscript Handoff."""
    write(root / "projCat" / "papers" / "paper_2024.pdf", make_pdf("CO2 Electroreduction", "Wang Lin", "2024", "10.1038/s41929-024-00111-x"))
    write(root / "projCat" / "backup" / "co2_copy_renamed.pdf", make_pdf("CO2 Electroreduction", "Wang Lin", "2024", "10.1038/s41929-024-00111-x"))
    write(root / "projCat" / "refs" / "refs.bib",
          "@article{Wang2024,\n  title={CO2 Electroreduction},\n  author={Wang, Lin},\n  year={2024},\n  doi={10.1038/s41929-024-00111-x},\n  file={:../papers/paper_2024.pdf:PDF}\n}\n")
    write(root / "projCat" / "refs" / "supplement.ris",
          "TY  - JOUR\nTI  - Copper Facet Selectivity\nAU  - Liu, Yang\nPY  - 2023\nDO  - 10.1021/acscatal.3c00999\nL1  - ../papers/missing_cu.pdf\nER  - \n")
    p1 = root / "projCat" / "manuscript" / "draft_v1.md"
    p2 = root / "projCat" / "manuscript" / "draft_v2.md"
    write(p1, "---\ntitle: CO2 Manuscript\nauthor: Wang Lin\nyear: 2024\nproject: projCat\n---\n# v1\nSee [fig](../figs/fig_1.png).\n")
    write(p2, "---\ntitle: CO2 Manuscript\nauthor: Wang Lin\nyear: 2024\nproject: projCat\nsupersedes: draft_v1.md\n---\n# v2\nAdded DFT table. See [missing](../data/dft_missing.csv).\n")
    os.utime(p2, (1700000000, 1700000000))
    os.utime(p1, (1710000000, 1710000000))  # inverted mtime
    write(root / "projCat" / "figs" / "fig_1.png", b"\x89PNG\r\n\x1a\n\x00fig1")
    write(root / "projCat" / "figs" / "fig_2.png", b"\x89PNG\r\n\x1a\n\x00fig2")
    ground_truth = {
        "true_exact_dupe_groups": 1,
        "true_chains": 1,
        "true_latest_draft": "projCat/manuscript/draft_v2.md",
        "true_broken_links": 2,
        "expected_content_meta_files": 5,  # 2 pdfs + 1 bib + 1 ris + 2 md (actually 6, min 5 with author/title/doi/record_count)
    }
    return ground_truth


def build_batch_b(root):
    """Batch B: Messy Lab Instrument Data & Versioned Analysis with Collisions."""
    write(root / "runA" / "results.csv", "sample,val\nA1,1.0\n")
    write(root / "runB" / "results.csv", "sample,val\nB1,2.0\n")  # SAME NAME, DIFFERENT CONTENT!
    write(root / "runC" / "sample_01.csv", "x,y\n1,2\n")
    write(root / "runC" / "sample_02.csv", "x,y\n3,4\n")
    write(root / "runC" / "sample_03.csv", "x,y\n5,6\n")
    write(root / "runA" / "companion.csv",
          "path,instrument,author,year,project,retention_policy\n"
          "runA/results.csv,ICP-MS-7900,Zhao Qi,2024,LabX,5_years\n"
          "runB/results.csv,ICP-MS-7900,Zhao Qi,2024,LabX,5_years\n")
    write(root / "runA" / "old_pipeline.py", "print('v1')\n")
    write(root / "runA" / "canonical_pipeline.py", "print('v2')\n")
    write(root / "runA" / "VERSION_NOTES.md", "old_pipeline.py -> canonical_pipeline.py\n")
    ground_truth = {
        "true_exact_dupe_groups": 0,
        "true_chains": 1,
        "true_latest_pipeline": "runA/canonical_pipeline.py",
        "true_collision_pairs": 1,
    }
    return ground_truth


def build_batch_c(root):
    """Batch C: Adversarial Recovery & Audit Batch (malformed bib/ris, corrupt zip, zip-slip, long CN, zero-byte)."""
    write(root / "lab" / "refs_bad.bib", "@article{k1, title={Unclosed}\n")
    write(root / "lab" / "refs_bad.ris", "TY  - JOUR\nAU  - Test\n")
    write(root / "lab" / "corrupt.zip", b"PK\x03\x04bad")
    with zipfile.ZipFile(root / "lab" / "slip.zip", "w") as zf:
        zf.writestr("../escape.txt", "nope")
    write(root / "lab" / "zero.dat", b"")
    write(root / "lab" / ("实验原始光谱数据_" * 9 + ".csv"), "wl,abs\n400,0.5\n")
    write(root / "lab" / "README.md", "# Lab Audit\nBroken ref: [raw](missing_spectrum.csv)\n")
    ground_truth = {
        "true_diagnostics_min": 4,  # malformed_bibtex, malformed_ris_unclosed, corrupt_archive, unsafe_archive_member
        "true_broken_links": 1,
    }
    return ground_truth


def evaluate_all():
    results = []
    with tempfile.TemporaryDirectory(prefix="flbench-") as tmp:
        batches = [
            ("Batch_A_Literature_Handoff", build_batch_a, {"layout": "project/year/type", "options": {"dedupe": "keep_all", "archive": True}}),
            ("Batch_B_Lab_Collisions_Versions", build_batch_b, {"layout": "type", "options": {"dedupe": "keep_all", "archive": True}}),
            ("Batch_C_Adversarial_Recovery", build_batch_c, {"layout": "project/year/type", "options": {"dedupe": "keep_all", "archive": True, "unpack_archives": True}}),
        ]
        for name, builder, cfg in batches:
            bdir = Path(tmp) / name
            fdir = bdir / "files"
            fdir.mkdir(parents=True)
            gt = builder(fdir)

            # Run Naive Baseline
            base_out = bdir / "baseline_out"
            base = run_naive_baseline(fdir, base_out)

            # Run science-file-library Skill
            case_path = bdir / "case.json"
            write(case_path, json.dumps({"case_id": name, "root": "files", **cfg}, ensure_ascii=False))
            skill_out = bdir / "skill_out"
            res = filelib.run_case(case_path, skill_out)
            val = validate_output.validate(skill_out, verify_hashes=True, case_path=case_path)
            manifest = json.loads((skill_out / "manifest.json").read_text(encoding="utf-8"))
            vchains = json.loads((skill_out / "version_chains.json").read_text(encoding="utf-8"))
            ops = json.loads((skill_out / "operations.json").read_text(encoding="utf-8"))["operations"]

            # Count files with non-filename content/companion metadata
            content_meta_files = sum(
                1 for e in manifest["files"]
                if any(
                    src.startswith(("content:", "companion_"))
                    for src in e.get("metadata_sources", {}).values()
                )
            )
            skill_overwrites = sum(1 for op in ops if op["status"] == "conflict_unresolved")
            skill_conflicts_saved = sum(1 for op in ops if op["status"] == "conflict_renamed")

            row = {
                "batch": name,
                "files": res["result"]["counts"]["scanned_files"],
                "baseline": {
                    "dupe_groups_found": len(base["naive_dupe_groups"]),
                    "data_loss_overwrites": base["overwrites_data_loss"],
                    "version_chains_found": len(base["naive_chains"]),
                    "latest_versions": {c["base"]: c["latest"] for c in base["naive_chains"]},
                    "content_metadata_files": base["metadata_fields_extracted_from_content"],
                    "broken_links_detected": base["broken_links_found"],
                    "diagnostics_detected": base["malformed_diagnostics_found"],
                    "archive_sha256_verified": base["archive_verified"],
                },
                "skill": {
                    "status": res["status"],
                    "validator_passed": val["valid"],
                    "dupe_groups_found": res["result"]["counts"]["duplicate_groups"],
                    "data_loss_overwrites": skill_overwrites,
                    "collisions_preserved_by_hash": skill_conflicts_saved,
                    "version_chains_found": res["result"]["counts"]["version_chains"],
                    "latest_versions": {c["base"]: c["latest_path"] for c in vchains["chains"]},
                    "mtime_inversions_flagged": len([a for a in vchains.get("anomalies", []) if a["code"] == "mtime_version_inversion"]),
                    "content_metadata_files": content_meta_files,
                    "broken_links_detected": res["result"]["counts"]["broken_links"],
                    "diagnostics_detected": res["result"]["counts"]["diagnostics"],
                    "archive_sha256_verified": bool(res["result"]["archive"] and res["result"]["archive"].get("verified")),
                },
                "ground_truth": gt,
            }
            results.append(row)
    return results


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    rows = evaluate_all()
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    print("Synthetic Local A/B Benchmark: Naive Filename Baseline vs science-file-library Skill")
    print("=" * 84)
    for r in rows:
        b, s, g = r["baseline"], r["skill"], r["ground_truth"]
        print(f"\n[{r['batch']}] ({r['files']} files) | validator_passed={s['validator_passed']} | status={s['status']}")
        print(f"  Exact Dupes Found   : baseline={b['dupe_groups_found']} | skill={s['dupe_groups_found']} | truth={g.get('true_exact_dupe_groups', 'n/a')}")
        print(f"  Collision Overwrites: baseline={b['data_loss_overwrites']} (DATA LOSS) | skill={s['data_loss_overwrites']} (preserved={s['collisions_preserved_by_hash']})")
        print(f"  Version Chains      : baseline={b['version_chains_found']} {b['latest_versions']} | skill={s['version_chains_found']} {s['latest_versions']} (mtime_inv={s['mtime_inversions_flagged']})")
        print(f"  Content Meta Files  : baseline={b['content_metadata_files']} | skill={s['content_metadata_files']}")
        print(f"  Broken Links Found  : baseline={b['broken_links_detected']} | skill={s['broken_links_detected']} | truth={g.get('true_broken_links', 0)}")
        print(f"  Malformed/Corrupt   : baseline={b['diagnostics_detected']} | skill={s['diagnostics_detected']}")
        print(f"  Archive SHA Verified: baseline={b['archive_sha256_verified']} | skill={s['archive_sha256_verified']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
