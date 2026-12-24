#!/usr/bin/env python3
"""Comprehensive offline self-test & adversarial suite for the Skill package.

Run: python -B -X utf8 tests/run_selftest.py
Uses only the Python standard library and scripts shipped in this Skill.
Generates all test PNGs/fixtures dynamically inside tempfile.TemporaryDirectory().
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import csv
import hashlib
import json
import math
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
SCRIPTS = PKG / "scripts"
sys.path.insert(0, str(SCRIPTS))
import make_demo_png  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail="") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def run_script(script_name: str, args: list[str], expect_rc: int = 0, cwd: Path | None = None) -> dict:
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / script_name), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(cwd) if cwd else None,
    )
    if proc.returncode != expect_rc:
        raise AssertionError(
            f"{script_name} {args} rc={proc.returncode} (expected {expect_rc}):\n"
            f"stdout={proc.stdout}\nstderr={proc.stderr}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise AssertionError(f"non-JSON stdout for {script_name} {args}: {proc.stdout!r} stderr={proc.stderr!r}")


def run_tool(args: list[str], expect_rc: int = 0, cwd: Path | None = None) -> dict:
    return run_script("chart_tool.py", args, expect_rc=expect_rc, cwd=cwd)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="chart_selftest_") as tmp_str:
        tmp = Path(tmp_str)

        # ------------------------------------------------------------------
        # 1. Demo curve PNG + inspect
        # ------------------------------------------------------------------
        png = tmp / "demo.png"
        c = make_demo_png.build_curve_canvas()
        make_demo_png.write_png_rgb(png, make_demo_png.W, make_demo_png.H, c.rgb)
        check("demo_png_created", png.exists() and png.stat().st_size > 1000)

        info = run_tool(["inspect", "--image", str(png)], cwd=tmp)
        check("inspect_size", info["width"] == 560 and info["height"] == 400, info.get("width"))
        check("inspect_axis_row_candidate", 320 in info["dark_row_candidates"], info.get("dark_row_candidates"))
        check("inspect_axis_col_candidate", 80 in info["dark_col_candidates"], info.get("dark_col_candidates"))
        reds = [tuple(c0["rgb"]) for c0 in info["saturated_colors"]]
        check("inspect_finds_red_and_blue", (214, 39, 40) in reds and (31, 119, 180) in reds, reds[:6])
        check("inspect_has_color_clusters", len(info.get("color_clusters", [])) >= 2, info.get("color_clusters"))

        # Adversarial: anti-aliased / slightly jittered RGB curve still grouped in color_clusters
        noisy = make_demo_png.Canvas(200, 120)
        for px in range(20, 180):
            jitter = (px % 5) - 2
            noisy.disc(px, 60, 1.5, (214 + jitter, 39 - jitter, 40 + jitter))
        noisy_png = tmp / "noisy.png"
        make_demo_png.write_png_rgb(noisy_png, noisy.w, noisy.h, noisy.rgb)
        ninfo = run_tool(["inspect", "--image", str(noisy_png)])
        sat_clusters = [cl for cl in ninfo["color_clusters"] if cl["is_saturated"] and cl["mean_rgb"][0] > 180]
        check("inspect_clusters_jittered_curve", bool(sat_clusters) and sat_clusters[0]["count"] > 200, sat_clusters)

        # ------------------------------------------------------------------
        # 2. Linear & Log10 calibration + bugfix verification
        # ------------------------------------------------------------------
        calib_spec = {
            "axes": {
                "x": {"type": "linear", "unit": "s", "points": [[80, 0], [470, 10]]},
                "y": {"type": "linear", "unit": "a.u.", "points": [[320, 0], [40, 100]]},
            }
        }
        (tmp / "calib.json").write_text(json.dumps(calib_spec), encoding="utf-8")
        calib = run_tool(["calibrate", "--spec", str(tmp / "calib.json")])
        xa, ya = calib["axes"]["x"], calib["axes"]["y"]
        check("calib_x_slope", abs(xa["slope"] - 10 / 390) < 1e-12, xa["slope"])
        check("calib_y_slope", abs(ya["slope"] - (-100 / 280)) < 1e-12, ya["slope"])
        check("calib_residual_zero", xa["rms_residual_data_units"] < 1e-9 and ya["rms_residual_data_units"] < 1e-9)
        check("calib_no_warning", "warning" not in xa and "warning" not in ya)

        # Log10 calibration across large dynamic range (1..1e6) and small range (1e-6..1e-3)
        log_spec = {
            "axes": {
                "x": {"type": "linear", "points": [[0, 0], [100, 1]]},
                "y": {"type": "log10", "points": [[300, 1], [200, 1000], [100, 1e6]]},
            }
        }
        (tmp / "log_spec.json").write_text(json.dumps(log_spec), encoding="utf-8")
        log_cal = run_tool(["calibrate", "--spec", str(tmp / "log_spec.json")])
        ly = log_cal["axes"]["y"]
        check("calib_log_large_range_no_false_warning", "warning" not in ly and ly["rms_residual_axis_units"] < 1e-9, ly)

        log_small_bad = {
            "axes": {
                "x": {"type": "linear", "points": [[0, 0], [100, 1]]},
                "y": {"type": "log10", "points": [[300, 1e-6], [200, 1e-3], [100, 1e-5]]},  # non-monotonic & bad fit
            }
        }
        (tmp / "log_small_bad.json").write_text(json.dumps(log_small_bad), encoding="utf-8")
        log_bad_cal = run_tool(["calibrate", "--spec", str(tmp / "log_small_bad.json")])
        check("calib_log_small_catches_nonmonotonic_and_bad_fit", "warning" in log_bad_cal["axes"]["y"], log_bad_cal["axes"]["y"])

        # Project linear + log10 + intervals (--x, --y, --px2, --py2)
        log_2pt = {
            "axes": {
                "x": {"type": "linear", "points": [[0, 0], [100, 1]]},
                "y": {"type": "log10", "points": [[200, 1], [100, 1000]]},
            }
        }
        (tmp / "log_2pt.json").write_text(json.dumps(log_2pt), encoding="utf-8")
        proj = run_tool(["project", "--calib", str(tmp / "log_2pt.json"), "--x", "150", "--axis", "y"])
        check("project_log_150", abs(proj["y_value"] - 10 ** 1.5) < 1e-6, proj)
        proj2 = run_tool(["project", "--calib", str(tmp / "calib.json"), "--x", "275", "--y", "180", "--py2", "152"])
        check("project_xy_and_interval", abs(proj2["x_value"] - 5.0) < 1e-9 and abs(proj2["y_value"] - 50.0) < 1e-9 and abs(proj2["dy_value"] - 10.0) < 1e-9, proj2)

        log_neg = {
            "axes": {
                "x": {"type": "linear", "points": [[0, 0], [100, 1]]},
                "y": {"type": "log10", "points": [[200, 1], [100, -10]]},
            }
        }
        (tmp / "log_neg.json").write_text(json.dumps(log_neg), encoding="utf-8")
        err = run_tool(["calibrate", "--spec", str(tmp / "log_neg.json")], expect_rc=2)
        check("calib_log_rejects_nonpositive", err.get("ok") is False and "positive" in err.get("error", ""), err)

        # ------------------------------------------------------------------
        # 3. Extract curve + markers + CSV + bugfixes
        # ------------------------------------------------------------------
        csv_out = tmp / "curve.csv"
        extract_spec = {
            "image": str(png),
            "calibration_file": str(tmp / "calib.json"),
            "plot_region": {"left": 80, "top": 40, "right": 470, "bottom": 320},
            "series": [
                {"name": "red_curve", "color": [214, 39, 40], "tolerance": 45, "mode": "curve", "x_step": 1}
            ],
        }
        (tmp / "extract.json").write_text(json.dumps(extract_spec), encoding="utf-8")
        out = run_tool(["extract", "--spec", str(tmp / "extract.json"), "--csv", str(csv_out)])
        series = out["series"][0]
        check("curve_found", series["n_points"] > 300, series["n_points"])
        check("curve_no_warnings", series["warnings"] == [], series["warnings"])
        max_err = max(abs(pt["y"] - (30.0 + 5.0 * pt["x"] + 8.0 * math.sin(1.1 * pt["x"]))) for pt in series["points"])
        check("curve_accuracy_lt_2_units", max_err < 2.0, f"max_err={max_err:.3f}")
        check("curve_summary_present", series["summary"] is not None and 74.0 < series["summary"]["y_max"] < 76.0, series["summary"])
        with csv_out.open("r", encoding="utf-8") as f:
            csv_rows = list(csv.reader(f))
        check("extract_csv_written", len(csv_rows) == series["n_points"] + 1 and csv_rows[0][0] == "series", len(csv_rows))

        # Markers
        marker_spec = {
            "image": str(png),
            "calibration": calib,
            "plot_region": {"left": 80, "top": 40, "right": 470, "bottom": 320},
            "series": [
                {"name": "blue_markers", "color": [31, 119, 180], "tolerance": 45, "mode": "markers", "min_component_area": 10}
            ],
        }
        (tmp / "markers.json").write_text(json.dumps(marker_spec), encoding="utf-8")
        mout = run_tool(["extract", "--spec", str(tmp / "markers.json")])
        ms = mout["series"][0]
        expect = [(1, 15), (3, 25), (5, 35), (7, 45), (9, 55)]
        ok = ms["n_points"] == 5 and all(
            abs(pt["x"] - ex) <= 0.15 and abs(pt["y"] - ey) <= 0.6 and 70 <= pt["area"] <= 90
            for pt, (ex, ey) in zip(ms["points"], expect)
        )
        check("markers_count_and_accuracy", ok, ms["n_points"])

        # Auto plot_region bugfix: asymmetric x [120..480] vs y [300..60] must NOT mix x and y!
        asym_spec = {
            "image": str(png),
            "axes": {
                "x": {"type": "linear", "points": [[120, 0], [480, 10]]},
                "y": {"type": "linear", "points": [[300, 0], [60, 100]]},
            },
            "series": [{"name": "none", "color": [1, 2, 3], "tolerance": 5, "mode": "curve"}],
        }
        (tmp / "asym.json").write_text(json.dumps(asym_spec), encoding="utf-8")
        aout = run_tool(["extract", "--spec", str(tmp / "asym.json")])
        pr = aout["plot_region"]
        check(
            "auto_region_uses_separate_xy_axes",
            pr["left"] == 120 and pr["right"] == 480 and pr["top"] == 60 and pr["bottom"] == 300,
            pr,
        )
        check("auto_region_warning", any("plot_region not given" in w for w in aout["warnings"]), aout["warnings"])
        check("empty_series_warning", aout["series"][0]["n_points"] == 0 and aout["series"][0]["warnings"])

        # Multi-cluster curve detection + log10 asymmetric y_err bounds
        mc = make_demo_png.Canvas(200, 200)
        mc.hline(120, 20, 180, (200, 30, 30), width=2)
        mc.hline(70, 20, 180, (200, 30, 30), width=2)
        mc_png = tmp / "multicluster.png"
        make_demo_png.write_png_rgb(mc_png, mc.w, mc.h, mc.rgb)
        mc_spec = {
            "image": str(mc_png),
            "axes": {
                "x": {"type": "linear", "points": [[20, 0], [180, 10]]},
                "y": {"type": "log10", "points": [[180, 1], [20, 1000]]},
            },
            "plot_region": {"left": 20, "top": 20, "right": 180, "bottom": 180},
            "series": [{"name": "two_lines", "color": [200, 30, 30], "tolerance": 20, "mode": "curve"}],
        }
        (tmp / "mc.json").write_text(json.dumps(mc_spec), encoding="utf-8")
        mcout = run_tool(["extract", "--spec", str(tmp / "mc.json")])
        mcs = mcout["series"][0]
        pt0 = mcs["points"][0]
        check(
            "multi_cluster_detected_and_warned",
            mcs["multi_cluster_columns"] > 100 and any("multiple disconnected" in w for w in mcs["warnings"]),
            mcs["warnings"],
        )
        check(
            "log10_asymmetric_y_err",
            (pt0["y_err_high"] - pt0["y"]) > (pt0["y"] - pt0["y_err_low"]),
            pt0,
        )

        # ------------------------------------------------------------------
        # 4. Crop with scale & grid
        # ------------------------------------------------------------------
        crop_png = tmp / "crop_grid.png"
        crop_out = run_tool([
            "crop", "--image", str(png), "--box", "70,30,270,230",
            "--scale", "2", "--grid", "50", "--out", str(crop_png),
        ])
        check("crop_dimensions", crop_out["output_size"] == {"width": 402, "height": 402}, crop_out)
        cinfo = run_tool(["inspect", "--image", str(crop_png)])
        check("crop_png_valid_and_readable", cinfo["width"] == 402 and cinfo["height"] == 402)

        # ------------------------------------------------------------------
        # 5. Measure: scale_bar, intervals, peaks
        # ------------------------------------------------------------------
        micro_png = tmp / "micro.png"
        mc_cv = make_demo_png.build_microscopy_canvas()
        make_demo_png.write_png_rgb(micro_png, mc_cv.w, mc_cv.h, mc_cv.rgb)

        spec_png = tmp / "spec.png"
        sp_cv = make_demo_png.build_spectrum_canvas()
        make_demo_png.write_png_rgb(spec_png, sp_cv.w, sp_cv.h, sp_cv.rgb)
        sp_extract_spec = {
            "image": str(spec_png),
            "axes": {
                "x": {"type": "linear", "unit": "nm", "points": [[80, 400], [470, 700]]},
                "y": {"type": "linear", "unit": "a.u.", "points": [[320, 0], [40, 1.0]]},
            },
            "plot_region": {"left": 80, "top": 40, "right": 470, "bottom": 320},
            "series": [{"name": "uv_vis", "color": [44, 160, 44], "tolerance": 40, "mode": "curve"}],
        }
        (tmp / "sp_extract.json").write_text(json.dumps(sp_extract_spec), encoding="utf-8")
        sp_ext_out = tmp / "sp_ext_out.json"
        run_tool(["extract", "--spec", str(tmp / "sp_extract.json"), "--out", str(sp_ext_out)])

        measure_spec = {
            "scale_bar": {
                "bar_px": [[260, 272], [360, 272]],
                "bar_value": 50.0,
                "unit": "um",
                "segments": [{"name": "disc_1", "p1": [120, 120], "p2": [160, 120]}],
                "areas_px": [{"name": "disc_1_area", "area_px": 1256.6}],
            },
            "calibration_file": str(tmp / "calib.json"),
            "intervals": [
                {
                    "name": "group_A",
                    "x_px": 158,
                    "baseline_px": 320,
                    "value_px": 180,
                    "error_top_px": 152,
                    "error_bottom_px": 208,
                    "error_meaning": "SD",
                }
            ],
            "peaks": {
                "extracted_file": str(sp_ext_out),
                "series_name": "uv_vis",
                "baseline": 0.08,
            },
        }
        (tmp / "measure.json").write_text(json.dumps(measure_spec), encoding="utf-8")
        mout_res = run_tool(["measure", "--spec", str(tmp / "measure.json")])
        sb_res = mout_res["scale_bar_result"]
        iv_res = mout_res["intervals_result"][0]
        pk_res = mout_res["peaks_result"]
        check(
            "measure_scale_bar",
            abs(sb_res["segments"][0]["value"] - 20.0) < 1e-6 and abs(sb_res["areas"][0]["equivalent_circular_diameter"] - 20.0) < 0.1,
            sb_res,
        )
        check(
            "measure_intervals",
            abs(iv_res["value"] - 50.0) < 1e-6 and abs(iv_res["error_half_width"] - 10.0) < 1e-6 and iv_res["error_meaning"] == "SD",
            iv_res,
        )
        check(
            "measure_spectrum_peaks_and_fwhm",
            len(pk_res) >= 2 and abs(pk_res[0]["x"] - 520.0) < 2.5 and abs(pk_res[1]["x"] - 615.0) < 2.5 and abs(pk_res[0].get("fwhm_est", 0) - 33.0) < 4.0,
            pk_res[:2],
        )

        # ------------------------------------------------------------------
        # 6. verify contract fixes & adversarial checks
        # ------------------------------------------------------------------
        good = {
            "case_id": "demo-case",
            "status": "answered",
            "result": {"points": [[1, 2]]},
            "claims": [
                {
                    "kind": "numeric_value",
                    "level": "directly_read",
                    "evidence": "red curve at pixel column 100",
                    "source_id": "demo.png",
                    "location": "Figure 1, main panel",
                }
            ],
            "uncertainties": [],
        }
        (tmp / "good.json").write_text(json.dumps(good), encoding="utf-8")
        v = run_tool(["verify", "--result", str(tmp / "good.json")])
        check("verify_good", v["valid"] is True and v["errors"] == [], v)

        # Check examples/example_result.json against examples/example_case.json!
        v_ex = run_tool([
            "verify",
            "--result", str(PKG / "examples" / "example_result.json"),
            "--case", str(PKG / "examples" / "example_case.json"),
        ])
        check("verify_example_result_against_example_case", v_ex["valid"] is True and v_ex["errors"] == [], v_ex)

        # case_id mismatch rejected
        bad_id = dict(good, case_id="WRONG-ID")
        (tmp / "bad_id.json").write_text(json.dumps(bad_id), encoding="utf-8")
        v_id = run_tool(["verify", "--result", str(tmp / "bad_id.json"), "--case", str(PKG / "examples" / "official_case.json")])
        check("verify_rejects_case_id_mismatch", v_id["valid"] is False and any("case_id mismatch" in e for e in v_id["errors"]), v_id)

        # dict output_contract missing custom key is an error
        custom_case = {"case_id": "C99", "output_contract": {"case_id": "id", "status": "st", "answers": "ans", "claims": "cl", "uncertainties": "u"}}
        (tmp / "custom_case.json").write_text(json.dumps(custom_case), encoding="utf-8")
        res_c99 = dict(good, case_id="C99")
        (tmp / "res_c99.json").write_text(json.dumps(res_c99), encoding="utf-8")
        v_c99 = run_tool(["verify", "--result", str(tmp / "res_c99.json"), "--case", str(tmp / "custom_case.json")])
        check("verify_dict_contract_missing_field_error", v_c99["valid"] is False and any("answers" in e for e in v_c99["errors"]), v_c99)

        # organizer_supplied_scope unmentioned table/image triggers warning
        off = dict(good, case_id="C01")
        (tmp / "off.json").write_text(json.dumps(off), encoding="utf-8")
        v_off = run_tool(["verify", "--result", str(tmp / "off.json"), "--case", str(PKG / "examples" / "official_case.json")])
        check("verify_official_case_no_contract_error", v_off["valid"] is True, v_off)
        check("verify_official_case_warns_unmentioned_scope", any("C01-P003" in w for w in v_off["warnings"]), v_off["warnings"])

        # Missing case_id, partial without reason, claim without location
        bad1 = dict(good)
        bad1.pop("case_id")
        (tmp / "bad1.json").write_text(json.dumps(bad1), encoding="utf-8")
        check("verify_missing_case_id", run_tool(["verify", "--result", str(tmp / "bad1.json")])["valid"] is False)
        bad2 = dict(good, status="partial")
        (tmp / "bad2.json").write_text(json.dumps(bad2), encoding="utf-8")
        check("verify_partial_requires_reason", run_tool(["verify", "--result", str(tmp / "bad2.json")])["valid"] is False)
        bad3 = dict(good, claims=[{"kind": "numeric_value", "evidence": "x", "source_id": "demo.png"}])
        (tmp / "bad3.json").write_text(json.dumps(bad3), encoding="utf-8")
        check("verify_evidence_requires_location", run_tool(["verify", "--result", str(tmp / "bad3.json")])["valid"] is False)

        # ------------------------------------------------------------------
        # 7. case_intake.py end-to-end (complete case + adversarial missing/SHA mismatch)
        # ------------------------------------------------------------------
        case_dir = tmp / "case_ok"
        (case_dir / "artifacts").mkdir(parents=True)
        img_target = case_dir / "artifacts" / "fig1.png"
        make_demo_png.write_png_rgb(img_target, make_demo_png.W, make_demo_png.H, c.rgb)
        img_sha = hashlib.sha256(img_target.read_bytes()).hexdigest()
        (case_dir / "task.md").write_text("# Task\nRead fig1.png and table T01-P001.", encoding="utf-8")
        (case_dir / "material.json").write_text(
            json.dumps({
                "blocks": [
                    {"paragraph_id": "T01-P001", "type": "table", "headers": ["Sample", "Strength (MPa)"], "rows": [["Control", "42.1"], ["Filled", "58.7"]]}
                ]
            }),
            encoding="utf-8",
        )
        (case_dir / "case.json").write_text(
            json.dumps({
                "case_id": "T01",
                "output_contract": ["case_id", "status", "result", "claims", "uncertainties", "table_summary"],
                "organizer_supplied_scope": {
                    "required_actual_image_files": [{"file": "artifacts/fig1.png", "sha256": img_sha}],
                    "required_literal_source_table_ids": ["T01-P001"],
                },
            }),
            encoding="utf-8",
        )
        work_ok = tmp / "work_ok"
        out_ok = tmp / "out_ok"
        intake_ok = run_script(
            "case_intake.py",
            ["--case", str(case_dir / "case.json"), "--task", str(case_dir / "task.md"), "--work", str(work_ok), "--out", str(out_ok)],
        )
        check(
            "intake_complete_case",
            intake_ok["ok"] is True
            and intake_ok["n_images_inspected"] == 1
            and intake_ok["required_table_ids_found"] == ["T01-P001"]
            and intake_ok["n_uncertainties"] == 0,
            intake_ok,
        )
        v_init = run_tool(["verify", "--result", str(out_ok / "result.json"), "--case", str(case_dir / "case.json")])
        check("intake_initial_result_passes_verify", v_init["valid"] is True and v_init["errors"] == [], v_init)

        # Adversarial: SHA mismatch + missing second image + missing table ID
        case_bad = tmp / "case_bad"
        (case_bad / "artifacts").mkdir(parents=True)
        make_demo_png.write_png_rgb(case_bad / "artifacts" / "fig1.png", make_demo_png.W, make_demo_png.H, c.rgb)
        (case_bad / "case.json").write_text(
            json.dumps({
                "case_id": "T02",
                "output_contract": {"case_id": "id", "status": "st", "result": "res", "claims": "cl", "uncertainties": "unc"},
                "organizer_supplied_scope": {
                    "required_actual_image_files": [
                        {"file": "artifacts/fig1.png", "sha256": "0" * 64},
                        {"file": "artifacts/missing.png", "sha256": "1" * 64},
                    ],
                    "required_literal_source_table_ids": ["T02-MISSING"],
                },
            }),
            encoding="utf-8",
        )
        intake_bad = run_script(
            "case_intake.py",
            ["--case", str(case_bad / "case.json"), "--task", str(case_bad / "task.md"), "--work", str(tmp / "work_bad"), "--out", str(tmp / "out_bad")],
        )
        check(
            "intake_adversarial_flags_sha_and_missing",
            intake_bad["n_images_inspected"] == 1
            and intake_bad["required_table_ids_missing"] == ["T02-MISSING"]
            and intake_bad["n_uncertainties"] >= 3,
            intake_bad,
        )

        # ------------------------------------------------------------------
        # 8. Malformed inputs & truncated PNG fail cleanly with rc=2
        # ------------------------------------------------------------------
        (tmp / "broken.json").write_text("{not json", encoding="utf-8")
        check("malformed_json_error", run_tool(["calibrate", "--spec", str(tmp / "broken.json")], expect_rc=2).get("ok") is False)
        check("missing_image_error", run_tool(["inspect", "--image", str(tmp / "missing.png")], expect_rc=2).get("ok") is False)
        trunc_png = tmp / "trunc.png"
        trunc_png.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR\x00\x00")
        check("truncated_png_error_clean", run_tool(["inspect", "--image", str(trunc_png)], expect_rc=2).get("ok") is False)

    # ----------------------------------------------------------------------
    # 9. Package hygiene & submission invariants
    # ----------------------------------------------------------------------
    allowed_exts = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg"}
    all_files = [p for p in PKG.rglob("*") if p.is_file()]
    bad_exts = [str(p.relative_to(PKG)) for p in all_files if p.suffix.lower() not in allowed_exts]
    has_pycache = any("__pycache__" in p.parts for p in PKG.rglob("*"))
    has_symlinks = any(p.is_symlink() for p in PKG.rglob("*"))
    check("pkg_extension_whitelist_only", not bad_exts, bad_exts)
    check("pkg_no_pycache_or_symlinks", (not has_pycache) and (not has_symlinks))
    gurl = (PKG / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0].strip()
    check(
        "pkg_github_url_exact",
        gurl == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-f35e4ca5",
        gurl,
    )

    print(f"\nSUMMARY pass={PASS} fail={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
