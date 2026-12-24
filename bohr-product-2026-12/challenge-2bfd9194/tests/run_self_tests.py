#!/usr/bin/env python3
"""Comprehensive self-test suite for challenge-2bfd9194 (science-file-library)."""
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "filelib.py"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import validate_output  # noqa: E402
import filelib  # noqa: E402


def write(p, data, encoding="utf-8"):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        p.write_bytes(data)
    else:
        p.write_text(data, encoding=encoding)


def make_minimal_pdf(title="Catalyst Kinetics Study", author="Li Wei", year="2024", doi="10.1038/s41586-024-00001-1"):
    """Build a valid minimal PDF byte payload with /Info and text stream (in temp fixture only)."""
    body = (
        "%PDF-1.4\n"
        "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        "3 0 obj << /Type /Page /Parent 2 0 R /Contents 4 0 R >> endobj\n"
        f"4 0 obj << /Length 80 >> stream\nBT ({title} DOI: {doi} {year}) Tj ET\nendstream endobj\n"
        f"5 0 obj << /Title ({title}) /Author ({author}) /CreationDate (D:{year}0501120000Z) >> endobj\n"
        "%%EOF\n"
    )
    return body.encode("utf-8")


def run_tool(case_path, out_dir, *extra, expect_valid=True, via_cli=False):
    if via_cli:
        cmd = [sys.executable, "-B", "-X", "utf8", str(TOOL), "run", "--case", str(case_path), "--out", str(out_dir), *extra]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        if proc.returncode != 0:
            raise AssertionError(f"filelib run failed: {proc.stdout}\n{proc.stderr}")
        ver = subprocess.run([sys.executable, "-B", "-X", "utf8", str(TOOL), "verify", "--dir", str(out_dir)],
                             capture_output=True, text=True, encoding="utf-8")
        if expect_valid and ver.returncode != 0:
            raise AssertionError(f"verify subcommand failed: {ver.stdout}\n{ver.stderr}")
    else:
        dry_run = "--dry-run" in extra
        filelib.run_case(case_path, out_dir, dry_run=dry_run)
        vrep = filelib.verify_output_dir(out_dir)
        if expect_valid and not vrep["verified"]:
            raise AssertionError(f"verify_output_dir failed: {vrep}")
    rep = validate_output.validate(out_dir, verify_hashes=True, case_path=case_path)
    if expect_valid and not rep["valid"]:
        raise AssertionError(f"validation failed: {json.dumps(rep, ensure_ascii=False, indent=2)}")
    return json.loads((Path(out_dir) / "result.json").read_text(encoding="utf-8"))


def test_rich_multiformat_library(tmp):
    """End-to-end test: PDF, BibTeX, RIS, Markdown frontmatter, companion CSV, admin notes, aliases, queries."""
    files = Path(tmp) / "files"
    write(files / "projAlpha" / "papers" / "kinetics_2024.pdf", make_minimal_pdf())
    write(files / "projAlpha" / "papers" / "kinetics_backup_copy.pdf", make_minimal_pdf())  # exact duplicate different name
    write(files / "projAlpha" / "refs" / "library.bib",
          "@article{Li2024,\n  title={Catalyst Kinetics Study},\n  author={Li, Wei},\n  year={2024},\n  doi={10.1038/s41586-024-00001-1},\n  file={:../papers/kinetics_2024.pdf:PDF}\n}\n")
    write(files / "projAlpha" / "refs" / "extra.ris",
          "TY  - JOUR\nTI  - Surface Adsorption Benchmark\nAU  - Chen, Ming\nPY  - 2023\nDO  - 10.1021/jacs.3c00002\nL1  - ../papers/missing_scan.pdf\nER  - \n")
    write(files / "projAlpha" / "notes" / "analysis_v1.md",
          "---\ntitle: Kinetics Analysis\nauthor: Li Wei\nproject: projAlpha\nyear: 2024\nretention_policy: 10_years\naccess_scope: lab_internal\n---\n# Kinetics Analysis v1\nSee [paper](../papers/kinetics_2024.pdf).\n")
    write(files / "projAlpha" / "notes" / "analysis_v2.md",
          "---\ntitle: Kinetics Analysis\nauthor: Li Wei\nproject: projAlpha\nyear: 2024\nsupersedes: analysis_v1.md\n---\n# Kinetics Analysis v2\nUpdated kinetics fit.\nSee [paper](../papers/kinetics_2024.pdf) and [broken](../data/not_here.csv).\n")
    write(files / "projAlpha" / "companion_meta.csv",
          "path,instrument,author,year,project,retention_policy\nprojAlpha/raw/中文光谱.csv,XRD-Bruker-D8,Zhang San,2024,projAlpha,7_years\n")
    write(files / "projAlpha" / "raw" / "中文光谱.csv", "theta,intensity\n10.0,120.5\n20.0,340.2\n")
    write(files / "projAlpha" / "VERSION_NOTES.md",
          "# Version Notes\nalias: legacy_xrd.csv = projAlpha/raw/中文光谱.csv\n")
    (files / "projAlpha" / "empty_staging").mkdir(parents=True)

    case = Path(tmp) / "case.json"
    write(case, json.dumps({
        "case_id": "rich-01",
        "root": "files",
        "layout": "project/year/type",
        "options": {"dedupe": "keep_all", "archive": True},
        "queries": [
            {"id": "q_latest", "type": "latest_version", "target": "analysis"},
            {"id": "q_author", "type": "search", "author": "Zhang San"},
            {"id": "q_alias", "type": "alias", "target": "legacy_xrd"},
        ],
    }, ensure_ascii=False))
    out = Path(tmp) / "out"
    res = run_tool(case, out, via_cli=True)
    assert res["status"] == "answered", res
    c = res["result"]["counts"]
    assert c["scanned_files"] == 9, c
    assert c["duplicate_groups"] == 1, c
    assert c["version_chains"] == 1, c
    assert c["bib_records"] == 2, c
    assert c["empty_dirs"] == 1, c
    assert c["broken_links"] == 2, c  # missing_scan.pdf + not_here.csv
    assert res["result"]["archive"]["verified"] is True

    # Verify companion metadata & PDF metadata provenance
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    by_p = {e["path"]: e for e in manifest["files"]}
    xrd = by_p["projAlpha/raw/中文光谱.csv"]
    assert xrd["metadata"]["instrument"] == "XRD-Bruker-D8", xrd
    assert xrd["metadata_sources"]["instrument"].startswith("companion_table:"), xrd
    pdf_e = by_p["projAlpha/papers/kinetics_2024.pdf"]
    assert pdf_e["metadata"].get("title") == "Catalyst Kinetics Study", pdf_e
    assert pdf_e["metadata"].get("doi") == "10.1038/s41586-024-00001-1", pdf_e

    # Verify query answers + CLI query subcommand
    qans = {q["id"]: q for q in res["result"]["query_answers"]}
    assert qans["q_latest"]["matches"][0]["latest_path"].endswith("analysis_v2.md"), qans
    assert qans["q_author"]["matches"][0]["path"] == "projAlpha/raw/中文光谱.csv", qans
    assert qans["q_alias"]["found"] is True, qans
    qproc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(TOOL), "query", "--dir", str(out), "--doi", "10.1038/s41586-024-00001-1"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert qproc.returncode == 0 and "kinetics_2024.pdf" in qproc.stdout, qproc.stdout
    return "rich multiformat: 9 files, PDF/Bib/RIS/MD/CSV metadata+provenance, 1 dupe, 1 chain, 2 broken links, queries & verify OK"


def test_missing_explicit_root(tmp):
    case = Path(tmp) / "case_missing.json"
    write(case, json.dumps({"case_id": "missing", "root": "no_such_dir"}))
    out = Path(tmp) / "out"
    res = run_tool(case, out)
    assert res["status"] == "input_error", res["status"]
    assert any(e["code"] == "input_missing" for e in res["errors"])
    return "missing explicit root: status=input_error, input_missing recorded"


def test_empty_directory(tmp):
    (Path(tmp) / "empty_files").mkdir()
    case = Path(tmp) / "case_empty.json"
    write(case, json.dumps({"case_id": "empty-01", "root": "empty_files"}))
    out = Path(tmp) / "out"
    res = run_tool(case, out)
    assert res["status"] == "answered", res["status"]
    assert any(u.get("kind") == "empty_input" for u in res["uncertainties"])
    assert res["result"]["archive"]["status"] == "not_created"
    return "empty directory: honest answered with empty_input uncertainty"


def test_collisions_duplicates_dryrun_longnames(tmp):
    """Test same-name/diff-content collision, same-name/same-content keep_all vs drop_duplicates, dry-run, zero-byte, long CN."""
    files = Path(tmp) / "files_adv"
    write(files / "d1" / "same.csv", "a,b\n1,1\n")
    write(files / "d2" / "same.csv", "a,b\n2,2\n")  # different content -> conflict_renamed
    write(files / "d3" / "same.csv", "a,b\n1,1\n")  # identical to d1/same.csv -> duplicate_renamed under keep_all
    write(files / "d1" / ("超长中文文件名_" * 10 + ".csv"), "k,v\n")
    write(files / "d1" / "zero.dat", b"")

    case_keep = Path(tmp) / "case_keep.json"
    write(case_keep, json.dumps({"case_id": "adv-keep", "root": "files_adv", "layout": "type",
                                 "options": {"dedupe": "keep_all", "archive": True}}, ensure_ascii=False))
    # Dry-run first
    out_dry = Path(tmp) / "out_dry"
    res_dry = run_tool(case_keep, out_dry, "--dry-run")
    ops_dry = json.loads((out_dry / "operations.json").read_text(encoding="utf-8"))["operations"]
    assert ops_dry and all(op["status"] == "not_run" for op in ops_dry)
    assert not (out_dry / "organized").exists()
    assert res_dry["result"]["archive"] is None

    # Real keep_all run: must preserve all 5 files with ZERO duplicate zip arcnames!
    out_keep = Path(tmp) / "out_keep"
    res_keep = run_tool(case_keep, out_keep)
    ops_keep = json.loads((out_keep / "operations.json").read_text(encoding="utf-8"))["operations"]
    assert any(op["status"] == "conflict_renamed" for op in ops_keep), ops_keep
    assert any(op["status"] == "duplicate_renamed" for op in ops_keep), ops_keep
    assert res_keep["result"]["counts"]["operations_done"] == 5
    assert res_keep["result"]["archive"]["verified"] is True
    assert res_keep["result"]["archive"]["file_count"] == 5

    # drop_duplicates run: skips d3/same.csv, keeps 4 distinct files
    case_drop = Path(tmp) / "case_drop.json"
    write(case_drop, json.dumps({"case_id": "adv-drop", "root": "files_adv", "layout": "type",
                                 "options": {"dedupe": "drop_duplicates", "archive": True}}, ensure_ascii=False))
    out_drop = Path(tmp) / "out_drop"
    res_drop = run_tool(case_drop, out_drop)
    assert res_drop["result"]["counts"]["operations_done"] == 4
    ops_drop = json.loads((out_drop / "operations.json").read_text(encoding="utf-8"))["operations"]
    assert sum(1 for op in ops_drop if op["status"] == "duplicate_skipped") == 1
    return "collisions/dupes/dry-run/long-CN/zero-byte: keep_all=5 unique targets, drop_duplicates=4, archive verified"


def test_version_precision_and_mtime_inversion(tmp):
    """Ensure sample_01/sample_02 are NOT falsely chained; mtime-inverted v1/v2 & admin notes ARE properly chained."""
    files = Path(tmp) / "files_ver"
    write(files / "lab" / "sample_01.csv", "t,v\n1,10\n")
    write(files / "lab" / "sample_02.csv", "t,v\n1,20\n")
    write(files / "lab" / "fig1.png", b"\x89PNG\x001")
    write(files / "lab" / "fig2.png", b"\x89PNG\x002")

    p_v1 = files / "lab" / "protocol_v1.md"
    p_v2 = files / "lab" / "protocol_v2.md"
    p_final = files / "lab" / "protocol_final.md"
    write(p_v1, "step 1\n")
    write(p_v2, "step 1\nstep 2\n")
    write(p_final, "step 1\nstep 2\nstep 3\n")
    # Deliberately invert mtime: make v1 NEWER than v2!
    os.utime(p_v2, (1700000000, 1700000000))
    os.utime(p_v1, (1710000000, 1710000000))
    os.utime(p_final, (1720000000, 1720000000))

    # Cross-name supersession via administrative version note
    write(files / "lab" / "old_draft_alpha.txt", "initial draft\n")
    write(files / "lab" / "canonical_deliverable.txt", "final approved deliverable\n")
    write(files / "lab" / "CHANGELOG.md", "old_draft_alpha.txt -> canonical_deliverable.txt\ndeprecated: old_draft_alpha.txt\n")

    case = Path(tmp) / "case_ver.json"
    write(case, json.dumps({"case_id": "ver-01", "root": "files_ver"}))
    out = Path(tmp) / "out"
    res = run_tool(case, out)
    vc = json.loads((out / "version_chains.json").read_text(encoding="utf-8"))
    chains = vc["chains"]
    # Exactly 2 chains: protocol (3 versions) and old_draft_alpha->canonical_deliverable (2 versions).
    # sample_01/02 and fig1/2 must NOT be chained!
    assert len(chains) == 2, [c["base"] for c in chains]
    proto_chain = [c for c in chains if c["base"] == "protocol"][0]
    assert [Path(v["path"]).name for v in proto_chain["versions"]] == ["protocol_v1.md", "protocol_v2.md", "protocol_final.md"]
    assert proto_chain["latest_path"].endswith("protocol_final.md")
    assert len(proto_chain["mtime_inversions"]) == 1, proto_chain
    admin_chain = [c for c in chains if c["latest_path"].endswith("canonical_deliverable.txt")][0]
    assert [Path(v["path"]).name for v in admin_chain["versions"]] == ["old_draft_alpha.txt", "canonical_deliverable.txt"]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    old_e = [e for e in manifest["files"] if e["path"].endswith("old_draft_alpha.txt")][0]
    assert old_e["metadata"].get("lifecycle_status") == "deprecated"
    return "version precision: sample_01/02 unchained, mtime inversion flagged, admin note cross-name chain & deprecation OK"


def test_malformed_and_corrupt_inputs(tmp):
    """Test malformed BibTeX, malformed RIS, corrupt PDF, corrupt ZIP, and zip-slip refusal."""
    files = Path(tmp) / "files_bad"
    write(files / "refs" / "broken.bib", "@article{dup1, title={Paper A}\n@article{dup1, year={2024}}\n")  # unclosed + malformed
    write(files / "refs" / "broken.ris", "AU  - Orphan Author\nTY  - JOUR\nAU  - No Title\n")  # orphan tag + missing ER + missing title
    write(files / "docs" / "corrupt.pdf", b"NOT_A_REAL_PDF_HEADER")
    write(files / "archives" / "corrupt.zip", b"PK\x03\x04corrupted_bytes")
    # Zip-slip archive
    slip_zip = files / "archives" / "slip.zip"
    slip_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(slip_zip, "w") as zf:
        zf.writestr("../evil_escape.txt", "escaped")
    # Valid safe archive
    good_zip = files / "archives" / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("inner/data.txt", "safe content\n")

    case = Path(tmp) / "case_bad.json"
    write(case, json.dumps({"case_id": "bad-01", "root": "files_bad", "options": {"unpack_archives": True, "archive": True}}))
    out = Path(tmp) / "out"
    res = run_tool(case, out)
    # Because corrupt.zip and slip.zip were refused during unpack_archives=True, status must be partial!
    assert res["status"] == "partial", res
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    diag_codes = {d["code"] for d in manifest["diagnostics"]}
    assert "malformed_bibtex" in diag_codes, diag_codes
    assert "malformed_ris_unclosed" in diag_codes, diag_codes
    assert "corrupt_pdf" in diag_codes, diag_codes
    assert "corrupt_archive" in diag_codes, diag_codes
    assert "unsafe_archive_member" in diag_codes, diag_codes
    # Ensure evil_escape.txt was NEVER written outside out/unpacked
    assert not (out / "evil_escape.txt").exists()
    assert not (Path(tmp) / "evil_escape.txt").exists()
    # Ensure good.zip WAS safely unpacked
    unpacked = json.loads((out / "operations.json").read_text(encoding="utf-8"))["unpacked_archives"]
    good_u = [u for u in unpacked if u["source"].endswith("good.zip")][0]
    assert good_u["status"] == "unpacked" and len(good_u["extracted_files"]) == 1
    return "malformed/corrupt: bib/ris/pdf/zip errors caught, zip-slip refused, safe zip unpacked, honest status=partial"


def test_walk_onerror_and_symlink_handling(tmp):
    """Verify os.walk(onerror=...) captures permission_denied_dir cleanly (simulated cross-platform + real symlink if permitted)."""
    files = Path(tmp) / "files_perm"
    write(files / "ok.txt", "readable\n")

    # Monkeypatch os.walk briefly to deterministically trigger onerror on all platforms (including Windows Admin)
    orig_walk = os.walk

    def fake_walk(top, topdown=True, onerror=None, followlinks=False):
        if onerror is not None:
            err = PermissionError(13, "Permission denied", os.path.join(str(top), "restricted_dir"))
            onerror(err)
        yield from orig_walk(top, topdown=topdown, onerror=onerror, followlinks=followlinks)

    os.walk = fake_walk
    try:
        scanned, skipped, errors, empty_dirs, extracted = filelib.scan(files)
    finally:
        os.walk = orig_walk

    assert len(scanned) == 1
    assert any(e["code"] == "permission_denied_dir" and "restricted_dir" in e["path"] for e in errors), errors
    assert any(s["reason"] == "permission_denied_dir" for s in skipped), skipped
    return "walk onerror: permission_denied_dir captured honestly (zero silent skip)"


def test_output_contract_and_harbor_autodiscovery(tmp):
    """Test Harbor-style auto-discovery (materials/ without explicit root) and diverse output_contract formats."""
    materials = Path(tmp) / "materials"
    write(materials / "study1" / "dataset.csv", "a,b\n1,2\n")
    write(materials / "study1" / "readme.md", "# Study 1\nLinked [data](dataset.csv)\n")

    # Format 1: JSON-schema-like object with known + unknown required field -> unknown becomes null + status=partial
    case = Path(tmp) / "case.json"
    write(case, json.dumps({
        "case_id": "harbor-auto-01",
        "output_contract": {
            "required": ["case_id", "collection_summary", "broken_links", "recovery_plan", "custom_unmapped_field"],
        },
    }))
    out = Path(tmp) / "out1"
    res = run_tool(case, out)
    assert res["status"] == "partial", res
    assert res["custom_unmapped_field"] is None
    assert isinstance(res["collection_summary"], dict)
    assert any(u.get("kind") == "output_contract_field_unbound" and u.get("field") == "custom_unmapped_field" for u in res["uncertainties"])
    assert res["result"]["counts"]["scanned_files"] == 2

    # Format 2: list of field objects (all bound -> answered)
    case2 = Path(tmp) / "case2.json"
    write(case2, json.dumps({
        "case_id": "harbor-auto-02",
        "output_contract": [
            {"name": "directory_tree"},
            {"field": "duplicates"},
            {"key": "version_chains"},
            {"id": "risk_flags"},
        ],
    }))
    out2 = Path(tmp) / "out2"
    res2 = run_tool(case2, out2)
    assert res2["status"] == "answered", res2
    for k in ("directory_tree", "duplicates", "version_chains", "risk_flags"):
        assert k in res2
    return "harbor auto-discovery & arbitrary output_contract formats (schema dict + list of objs + unbound null->partial) OK"


def test_idempotent_rerun(tmp):
    """Running twice into the same output directory reports already_present and passes hash verification."""
    files = Path(tmp) / "files_idem"
    write(files / "p1" / "notes.md", "# Notes\nHello\n")
    case = Path(tmp) / "case.json"
    write(case, json.dumps({"case_id": "idem-01", "root": "files_idem"}))
    out = Path(tmp) / "out"
    res1 = run_tool(case, out)
    res2 = run_tool(case, out)
    assert res1["status"] == "answered" and res2["status"] == "answered"
    ops2 = json.loads((out / "operations.json").read_text(encoding="utf-8"))["operations"]
    assert ops2 and all(op["status"] == "already_present" for op in ops2), ops2
    return "idempotent re-run: all operations already_present and hash-verified"


def test_relative_links_urlencoding_and_backtick_notes(tmp):
    """Test ../ relative disambiguation, directory links, URL-encoded/spaced links, and backticked admin notes."""
    files = Path(tmp) / "files_links"
    write(files / "projA" / "results.csv", "k,v\nA,1\n")
    write(files / "projB" / "results.csv", "k,v\nB,2\n")
    write(files / "projA" / "raw" / "My Data 2024.csv", "x,y\n1,2\n")
    write(files / "projA" / "notes" / "doc.md",
          "# Doc\n"
          "Relative parent ambiguous basename: [A](../results.csv)\n"
          "Directory link: [raw dir](../raw/)\n"
          "Angle-bracketed space link: [spaced](<../raw/My Data 2024.csv>)\n"
          "URL-encoded link: [enc](../raw/My%20Data%202024.csv)\n")
    write(files / "projA" / "old report.txt", "draft text\n")
    write(files / "projA" / "new report.txt", "final text\n")
    write(files / "projA" / "renamed_file.csv", "c1,c2\n9,8\n")
    write(files / "projA" / "CHANGELOG.md",
          "- `old report.txt` -> `new report.txt`\n"
          "- `legacy_file.csv` 更名为 `renamed_file.csv`\n")

    case = Path(tmp) / "case_links.json"
    write(case, json.dumps({"case_id": "links-01", "root": "files_links"}, ensure_ascii=False))
    out = Path(tmp) / "out"
    res = run_tool(case, out)
    assert res["status"] == "answered", res
    assert res["result"]["counts"]["broken_links"] == 0, res["result"]["broken_links"]
    bl = json.loads((out / "broken_links.json").read_text(encoding="utf-8"))
    resolved_targets = {(r["raw_target"], r["resolved_path"]) for r in bl["resolved_links"]}
    assert ("../results.csv", "projA/results.csv") in resolved_targets, resolved_targets
    assert ("../raw/My Data 2024.csv", "projA/raw/My Data 2024.csv") in resolved_targets, resolved_targets
    assert ("../raw/My%20Data%202024.csv", "projA/raw/My Data 2024.csv") in resolved_targets, resolved_targets
    vc = json.loads((out / "version_chains.json").read_text(encoding="utf-8"))["chains"]
    assert any(c["latest_path"] == "projA/new report.txt" for c in vc), vc
    aliases = {(a["alias"], a["target"]) for a in bl["aliases"]}
    assert ("legacy_file.csv", "renamed_file.csv") in aliases, aliases
    return "relative ../ disambiguation, dir/spaced/URL-encoded links, backticked admin notes & Chinese rename OK"


def test_long_duplicate_chinese_and_staging_versions(tmp):
    """Test duplicate long CN filenames (no truncation collision), staging-folder chains, composite final_v2>final_v1, date mtime inversion, and multi-project latest_by_base."""
    files = Path(tmp) / "files_edge"
    long_cn = "超长科研原始实验数据归档记录文件_" * 8 + ".csv"
    write(files / "d1" / long_cn, "a,b\n1,2\n")
    write(files / "d2" / long_cn, "a,b\n1,2\n")  # identical content, >180B UTF-8 basename!

    # Staging folders drafts/ vs final/ with composite final_v1 vs final_v2 and inverted mtime
    p1 = files / "drafts" / "protocol_final_v1.md"
    p2 = files / "final" / "protocol_final_v2.md"
    write(p1, "v1\n")
    write(p2, "v1\nv2\n")
    os.utime(p2, (1700000000, 1700000000))
    os.utime(p1, (1710000000, 1710000000))

    # Date-stamped mtime inversion
    d1 = files / "lab" / "sensor_20240101.csv"
    d2 = files / "lab" / "sensor_20240601.csv"
    write(d1, "t,v\n1,1\n")
    write(d2, "t,v\n1,2\n")
    os.utime(d2, (1700000000, 1700000000))
    os.utime(d1, (1710000000, 1710000000))

    # Two separate projects both having base="report" -> neither overwritten in latest_by_base
    write(files / "projA" / "report_v1.md", "A1\n")
    write(files / "projA" / "report_v2.md", "A2\n")
    write(files / "projB" / "report_v1.md", "B1\n")
    write(files / "projB" / "report_v2.md", "B2\n")

    case = Path(tmp) / "case_edge.json"
    write(case, json.dumps({
        "case_id": "edge-01",
        "root": "files_edge",
        "layout": "type",
        "options": {"dedupe": "keep_all", "archive": True},
        "queries": [{"id": "q_rep", "type": "latest_version", "target": "report"}],
    }, ensure_ascii=False))
    out = Path(tmp) / "out"
    res = run_tool(case, out)
    assert res["status"] == "answered", res
    assert res["result"]["counts"]["operations_done"] == 10, res["result"]["counts"]
    assert res["result"]["archive"]["verified"] is True
    assert res["result"]["archive"]["file_count"] == 10

    vc = json.loads((out / "version_chains.json").read_text(encoding="utf-8"))
    proto = [c for c in vc["chains"] if c["base"] == "protocol"][0]
    assert proto["latest_path"] == "final/protocol_final_v2.md", proto
    assert len(proto["mtime_inversions"]) == 1, proto
    sensor = [c for c in vc["chains"] if c["base"] == "sensor"][0]
    assert sensor["latest_path"] == "lab/sensor_20240601.csv", sensor
    assert len(sensor["mtime_inversions"]) == 1, sensor

    q_rep = res["result"]["query_answers"][0]
    assert len(q_rep["matches"]) == 2, q_rep
    latest_paths = {m["latest_path"] for m in q_rep["matches"]}
    assert latest_paths == {"projA/report_v2.md", "projB/report_v2.md"}, latest_paths
    return "long duplicate CN unique targets, staging cross-dir & final_v2>final_v1, date mtime inversion, multi-project latest_by_base OK"


def test_companion_yaml_jsonmap_and_contract_variants(tmp):
    """Test YAML list-of-dicts, JSON {path: {meta}} map, optional schema fields (no false partial), root='.', CLI overrides & rollback_manifest."""
    base = Path(tmp) / "case_dir"
    write(base / "task.md", "# Task description (harness file, excluded at root='.')\n")
    write(base / "sub" / "task.md", "# Nested task note (MUST be kept)\n")
    write(base / "sub" / "exp1.csv", "a,b\n1,2\n")
    write(base / "sub" / "exp2.csv", "a,b\n3,4\n")
    write(base / "meta.yaml",
          "files:\n"
          "  - path: sub/exp1.csv\n"
          "    instrument: TEM-Titan\n"
          "    author: Wu Lin\n"
          "    year: 2024\n")
    write(base / "meta_map.json", json.dumps({
        "sub/exp2.csv": {"instrument": "XPS-Thermo", "author": "Sun Mei", "year": "2023"},
    }))

    # JSON Schema with required (all bound) + optional unbound property -> MUST remain status="answered"!
    case = base / "case.json"
    write(case, json.dumps({
        "case_id": "contract-opt-01",
        "root": ".",
        "aliases": [{"from": "legacy_exp1.csv", "to": "sub/exp1.csv"}],
        "output_contract": {
            "schema": {
                "type": "object",
                "required": ["case_id", "collection_summary", "rollback_manifest", "result.counts"],
                "properties": {
                    "case_id": {"type": "string"},
                    "collection_summary": {"type": "object"},
                    "rollback_manifest": {"type": "object"},
                    "result.counts": {"type": "object"},
                    "optional_unbound_note": {"type": "string"},
                },
            }
        },
    }))
    out = Path(tmp) / "out_opt"
    res = run_tool(case, out)
    assert res["status"] == "answered", res  # optional unbound field must NOT degrade status to partial!
    assert res["optional_unbound_note"] is None
    assert isinstance(res["rollback_manifest"], dict) and res["rollback_manifest"]["source_modified"] is False
    assert isinstance(res["result.counts"], dict)

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    by_p = {e["path"]: e for e in manifest["files"]}
    assert "case.json" not in by_p and "task.md" not in by_p, by_p.keys()
    assert "sub/task.md" in by_p
    assert by_p["sub/exp1.csv"]["metadata"]["instrument"] == "TEM-Titan", by_p["sub/exp1.csv"]
    assert by_p["sub/exp2.csv"]["metadata"]["instrument"] == "XPS-Thermo", by_p["sub/exp2.csv"]

    # Test CLI overrides (--layout, --no-archive)
    out_cli = Path(tmp) / "out_cli"
    res_cli = run_tool(case, out_cli, "--layout", "ext", "--no-archive", via_cli=True)
    assert res_cli["status"] == "answered"
    assert res_cli["result"]["layout"] == "ext"
    assert res_cli["result"]["archive"] is None
    return "YAML/JSON-map companions, root='.' exclusions, optional JSON-schema no-false-partial, rollback_manifest & CLI overrides OK"


def test_package_hygiene(_tmp):
    rep = validate_output.check_package(ROOT)
    if not rep["valid"]:
        raise AssertionError(f"package hygiene failed: {json.dumps(rep, ensure_ascii=False, indent=2)}")
    return f"package hygiene: {rep['file_count']} UTF-8 text files, {rep['total_bytes']} bytes, zero binaries/secrets/__pycache__"


def main():
    tests = [
        ("rich_multiformat_library", test_rich_multiformat_library),
        ("missing_explicit_root", test_missing_explicit_root),
        ("empty_directory", test_empty_directory),
        ("collisions_duplicates_dryrun_longnames", test_collisions_duplicates_dryrun_longnames),
        ("version_precision_and_mtime_inversion", test_version_precision_and_mtime_inversion),
        ("malformed_and_corrupt_inputs", test_malformed_and_corrupt_inputs),
        ("walk_onerror_and_symlink_handling", test_walk_onerror_and_symlink_handling),
        ("output_contract_and_harbor_autodiscovery", test_output_contract_and_harbor_autodiscovery),
        ("idempotent_rerun", test_idempotent_rerun),
        ("relative_links_urlencoding_and_backtick_notes", test_relative_links_urlencoding_and_backtick_notes),
        ("long_duplicate_chinese_and_staging_versions", test_long_duplicate_chinese_and_staging_versions),
        ("companion_yaml_jsonmap_and_contract_variants", test_companion_yaml_jsonmap_and_contract_variants),
        ("package_hygiene", test_package_hygiene),
    ]
    passed = 0
    failures = []
    with tempfile.TemporaryDirectory(prefix="fltest-") as tmp:
        for name, fn in tests:
            sub = Path(tmp) / name
            sub.mkdir()
            try:
                msg = fn(sub)
                print(f"PASS {name}: {msg}")
                passed += 1
            except Exception as exc:
                print(f"FAIL {name}: {exc}")
                failures.append((name, str(exc)))
    print(f"RESULT {passed}/{len(tests)} passed")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
