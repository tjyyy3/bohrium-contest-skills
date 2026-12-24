#!/usr/bin/env python3
"""Comprehensive self-test suite for challenge-c6011c12 (series-figure-style-unify).

Run:
  python -B -X utf8 tests/run_self_tests.py
"""
import sys

sys.dont_write_bytecode = True

import json
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "series_style.py"
SCRIPTS_DIR = ROOT / "scripts"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SCRIPTS_DIR))

import validate_output  # noqa: E402
from design_tokens import audit_palette_accessibility, build_default_style  # noqa: E402


def write_json(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def make_tiny_png(path, width=32, height=24):
    """Create a valid minimal PNG file in temp dir ONLY (never inside the skill package)."""
    def _chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    raw_scanlines = b"".join(b"\x00" + b"\x00\x72\xb2" * width for _ in range(height))
    idat = _chunk(b"IDAT", zlib.compress(raw_scanlines))
    iend = _chunk(b"IEND", b"")
    Path(path).write_bytes(sig + ihdr + idat + iend)


def make_tiny_jpeg(path, width=64, height=48):
    """Create minimal JPEG header bytes with valid SOF0 dimensions in temp dir ONLY."""
    sof0_payload = struct.pack(">BHHB", 8, height, width, 1) + b"\x01\x11\x00"
    data = b"\xff\xd8\xff\xc0" + struct.pack(">H", len(sof0_payload) + 2) + sof0_payload + b"\xff\xd9"
    Path(path).write_bytes(data)


def run_cli(args, expect_ok=True):
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(TOOL)] + args,
        capture_output=True, text=True, encoding="utf-8",
    )
    if expect_ok and proc.returncode != 0:
        raise AssertionError(f"CLI failed ({proc.returncode}): {' '.join(args)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return proc


def base_case():
    return {
        "case_id": "series-ex",
        "palette_preset": "okabe-ito",
        "assets": [
            {"asset_id": "mixer", "role": "Sample mixer"},
            {"asset_id": "valve", "role": "Control valve"},
            {"asset_id": "sensor", "role": "Temperature sensor"},
        ],
        "mapping": [
            {"asset_id": "mixer", "semantic_role": "Sample mixer", "shape": "circle", "palette_index": 0},
            {"asset_id": "valve", "semantic_role": "Control valve", "shape": "rounded-rect", "palette_index": 1},
            {"asset_id": "sensor", "semantic_role": "Temperature sensor", "shape": "diamond", "palette_index": 2},
        ],
        "style": {
            "name": "paper-series-a",
            "font_family": "Arial, Noto Sans CJK SC, sans-serif",
            "font_size": 12,
            "title_size": 15,
            "panel_label_style": "upper_bold",
            "stroke_width": 1.5,
        },
        "figures": [
            {
                "figure_id": "fig-setup",
                "title": "Experimental setup",
                "layout": {"orientation": "horizontal"},
                "scales": [{"scale_group": "temp", "unit": "K", "min": 300, "max": 900, "shared": True}],
                "nodes": [
                    {"id": "n1", "label": "Gas mixer", "asset_id": "mixer"},
                    {"id": "n2", "label": "Control valve", "asset_id": "valve"},
                ],
                "edges": [{"from": "n1", "to": "n2", "label": "flow"}],
            },
            {
                "figure_id": "fig-measure",
                "title": "Measurement chain",
                "layout": {"orientation": "vertical"},
                "scales": [{"scale_group": "temp", "unit": "K", "min": 300, "max": 900, "shared": True}],
                "nodes": [
                    {"id": "n1", "label": "Reactor", "asset_id": "mixer"},
                    {"id": "n2", "label": "Sensor", "asset_id": "sensor"},
                ],
                "edges": [{"from": "n1", "to": "n2"}],
            },
        ],
    }


def test_series_build_and_incremental_reuse(tmp):
    case1 = base_case()
    c1 = Path(tmp) / "case1.json"
    out1 = Path(tmp) / "out1"
    write_json(c1, case1)
    run_cli(["build", "--case", str(c1), "--out", str(out1)])
    rep1 = validate_output.validate_dir(out1, c1)
    assert rep1["valid"], rep1
    for fname in ("style.json", "design_tokens.json", "series_style.css", "series_style.mplstyle",
                  "mapping.json", "asset_manifest.json", "prompt_specs.json", "result.json"):
        assert (out1 / fname).is_file(), f"missing {fname}"

    r1 = json.loads((out1 / "result.json").read_text(encoding="utf-8"))
    s1 = json.loads((out1 / "style.json").read_text(encoding="utf-8"))["style"]
    assert r1["status"] == "success", r1["status_reason"]
    assert r1["accessibility"]["cvd_safe"] is True
    assert r1["accessibility"]["wcag_aa_text_pass"] is True
    assert "svg.fonttype: none" in (out1 / "series_style.mplstyle").read_text(encoding="utf-8")
    assert "--series-color-0:" in (out1 / "series_style.css").read_text(encoding="utf-8")

    # Add a 3rd figure + replace fig-measure; try conflicting case style to verify existing style lock!
    case2 = base_case()
    case2["case_id"] = "series-add-replace"
    case2["style"] = {"font_family": "Comic Sans MS", "palette": ["#FF0000", "#00FF00"]}  # must be locked out!
    del case2["mapping"]
    case2["figures"][1] = {
        "figure_id": "fig-measure",
        "title": "Measurement chain (updated)",
        "layout": {"orientation": "vertical"},
        "scales": [{"scale_group": "temp", "unit": "K", "min": 300, "max": 900, "shared": True}],
        "nodes": [
            {"id": "n1", "label": "Reactor v2", "asset_id": "mixer"},
            {"id": "n2", "label": "Sensor v2", "asset_id": "sensor"},
        ],
        "edges": [{"from": "n1", "to": "n2"}],
    }
    case2["figures"].append({
        "figure_id": "fig-calib",
        "title": "Calibration loop",
        "layout": {"orientation": "grid", "cols": 2},
        "nodes": [
            {"id": "n1", "label": "Calibration gas", "asset_id": "mixer"},
            {"id": "n2", "label": "Valve 2", "asset_id": "valve"},
            {"label": "Sensor 2", "asset_id": "sensor"},
        ],
        "edges": [{"from": "n1", "to": "n2"}],
    })
    c2 = Path(tmp) / "case2.json"
    out2 = Path(tmp) / "out2"
    write_json(c2, case2)
    run_cli([
        "build", "--case", str(c2), "--out", str(out2),
        "--existing-style", str(out1 / "style.json"),
        "--existing-mapping", str(out1 / "mapping.json"),
    ])
    rep2 = validate_output.validate_dir(out2, c2)
    assert rep2["valid"], rep2
    s2 = json.loads((out2 / "style.json").read_text(encoding="utf-8"))["style"]
    for k in ("name", "font_family", "font_size", "title_size", "palette", "stroke_width", "panel_label_style"):
        assert s1[k] == s2[k], f"locked token {k} drifted: {s1[k]} vs {s2[k]}"
    r2 = json.loads((out2 / "result.json").read_text(encoding="utf-8"))
    assert any(u.get("kind") == "locked_style_conflicts" for u in r2["uncertainties"])
    svg_new = (out2 / "figures" / "fig-calib.svg").read_text(encoding="utf-8")
    assert 'data-panel-label="C"' in svg_new and "Calibration gas" in svg_new
    return "2->3 figures + replace, locked existing style/mapping resisted override, CSS/mplstyle/tokens exported"


def test_colorblind_accessibility_and_scale_mismatch(tmp):
    # Verify default Okabe-Ito passes CVD check while classic red/green fails CVD check
    ok_acc = audit_palette_accessibility(build_default_style("okabe-ito")["palette"])
    assert ok_acc["cvd_safe"] is True and ok_acc["wcag_aa_text_pass"] is True, ok_acc
    bad_acc = audit_palette_accessibility(["#CC0000", "#008800"])
    assert bad_acc["cvd_safe"] is False and len(bad_acc["cvd_warnings"]) >= 1, bad_acc

    # Verify cross-figure scale unit/range mismatch is detected!
    case = base_case()
    case["case_id"] = "scale-drift"
    case["figures"][1]["scales"] = [{"scale_group": "temp", "unit": "C", "min": 0, "max": 600, "shared": True}]
    cpath = Path(tmp) / "scale_case.json"
    out = Path(tmp) / "scale_out"
    write_json(cpath, case)
    run_cli(["build", "--case", str(cpath), "--out", str(out)])
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert r["status"] == "partial" and r["checks"]["valid"] is False
    assert any("scale_unit_mismatch" in e for e in r["checks"]["errors"]), r["checks"]["errors"]
    assert any("scale_range_mismatch" in e for e in r["checks"]["errors"]), r["checks"]["errors"]
    return "Okabe-Ito CVD pass, red/green CVD confusion caught, cross-figure shared scale unit/range drift caught"


def test_extract_audit_and_fix_svg_css_matplotlib(tmp):
    # Create canonical reference SVG + drifted SVG + drifted CSS + drifted matplotlib script
    ref_svg = Path(tmp) / "ref.svg"
    ref_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200">'
        '<rect x="0" y="0" width="400" height="200" fill="#FFFFFF"/>'
        '<text x="20" y="30" font-family="Arial, sans-serif" font-size="15" fill="#222222" data-panel-label="A">A</text>'
        '<circle cx="100" cy="100" r="20" fill="#0072B2" stroke="#222222" stroke-width="1.5" data-node-id="n1"/>'
        '<rect x="200" y="80" width="40" height="40" fill="#E69F00" stroke="#222222" stroke-width="1.5" data-node-id="n2"/>'
        '<text x="100" y="145" font-family="Arial, sans-serif" font-size="12" fill="#222222">Catalyst Bed</text>'
        '</svg>\n',
        encoding="utf-8",
    )
    style_path = Path(tmp) / "extracted_style.json"
    run_cli(["extract", "--sources", str(ref_svg), "--out", str(style_path)])

    drifted_svg = Path(tmp) / "drifted.svg"
    drifted_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200">'
        '<rect x="0" y="0" width="400" height="200" fill="#FAFAFA"/>'
        '<text x="20" y="30" font-family="Times New Roman" font-size="17" fill="#444444" data-panel-label="(b)">(b)</text>'
        '<circle cx="100" cy="100" r="20" fill="#1155CC" stroke="#555555" stroke-width="3.2" data-node-id="n1"/>'
        '<text x="100" y="145" font-family="Comic Sans MS" font-size="11" fill="#444444">Catalyst Bed &amp; Flow</text>'
        '</svg>\n',
        encoding="utf-8",
    )
    drifted_css = Path(tmp) / "drifted.css"
    drifted_css.write_text(
        ".node { fill: #1155CC; font-family: Times New Roman; font-size: 17px; stroke-width: 3.2; }\n",
        encoding="utf-8",
    )
    drifted_py = Path(tmp) / "drifted_plot.py"
    drifted_py.write_text(
        "import matplotlib.pyplot as plt\n"
        "plt.plot([1, 2], [3, 4], color='#1155CC', linewidth=3.2)\n"
        "plt.title('Kinetics', fontsize=17, fontname='Times New Roman')\n"
        "plt.savefig('fig.svg')\n",
        encoding="utf-8",
    )

    # Audit before fix must fail (drift detected across all 3)
    aud_before = run_cli(["audit", "--style", str(style_path), "--files", str(drifted_svg), str(drifted_css), str(drifted_py)], expect_ok=False)
    assert aud_before.returncode == 1
    rep_before = json.loads(aud_before.stdout)
    assert rep_before["valid"] is False
    assert all(f["drift_count"] > 0 for f in rep_before["files"]), rep_before

    # Fix all 3 into fixed_dir
    fixed_dir = Path(tmp) / "fixed"
    fx_proc = run_cli(["fix", "--style", str(style_path), "--files", str(drifted_svg), str(drifted_css), str(drifted_py), "--out-dir", str(fixed_dir)])
    fx_rep = json.loads(fx_proc.stdout)
    assert fx_rep["ok"] is True
    for r in fx_rep["results"]:
        assert r["after_drift_count"] == 0 and r["valid_after"] is True, r

    # Re-audit fixed files must pass cleanly with zero drift and preserved scientific text!
    aud_after = run_cli([
        "audit", "--style", str(style_path), "--files",
        str(fixed_dir / "drifted.svg"), str(fixed_dir / "drifted.css"), str(fixed_dir / "drifted_plot.py"),
    ])
    rep_after = json.loads(aud_after.stdout)
    assert rep_after["valid"] is True, rep_after
    fixed_svg_text = (fixed_dir / "drifted.svg").read_text(encoding="utf-8")
    assert "Catalyst Bed &amp; Flow" in fixed_svg_text
    assert 'data-panel-label="B"' in fixed_svg_text
    fixed_py_text = (fixed_dir / "drifted_plot.py").read_text(encoding="utf-8")
    assert "'svg.fonttype': 'none'" in fixed_py_text and "Kinetics" in fixed_py_text
    return "extracted tokens from ref SVG, detected & auto-fixed drift to 0 across SVG/CSS/matplotlib with verbatim text preserved"


def test_hybrid_asset_embedding_and_honest_raster_handling(tmp):
    assets_src = Path(tmp) / "raw_assets"
    assets_src.mkdir()
    icon_png = assets_src / "mixer_icon.png"
    make_tiny_png(icon_png, width=48, height=48)
    raw_photo = Path(tmp) / "microscopy_panel.jpg"
    make_tiny_jpeg(raw_photo, width=640, height=480)

    # 1. inspect-raster CLI check
    ir = run_cli(["inspect-raster", "--files", str(icon_png), str(raw_photo)])
    ir_doc = json.loads(ir.stdout)
    assert ir_doc["files"][0]["format"] == "PNG" and ir_doc["files"][0]["width"] == 48
    assert ir_doc["files"][1]["format"] == "JPEG" and ir_doc["files"][1]["width"] == 640 and ir_doc["files"][1]["height"] == 480

    # 2. Mixed case: fig1 embeds raster asset_file inside editable SVG; fig2 is raster-only!
    case = {
        "case_id": "hybrid-raster",
        "asset_dir": str(assets_src),
        "assets": [{"asset_id": "mixer", "role": "Mixer", "asset_file": "mixer_icon.png"}],
        "mapping": [{"asset_id": "mixer", "semantic_role": "Mixer", "shape": "circle", "palette_index": 0, "asset_file": "mixer_icon.png"}],
        "figures": [
            {
                "figure_id": "fig-hybrid",
                "title": "Hybrid schematic",
                "nodes": [
                    {"id": "n1", "label": "Primary mixer", "asset_id": "mixer"},
                    {"id": "n2", "label": "Collector", "shape": "hexagon"},
                ],
                "edges": [{"from": "n1", "to": "n2"}],
            },
            {
                "figure_id": "fig-raster-only",
                "title": "Microscopy raster figure",
                "source_image": str(raw_photo),
            },
        ],
    }
    cpath = Path(tmp) / "hybrid_case.json"
    out = Path(tmp) / "hybrid_out"
    write_json(cpath, case)
    run_cli(["build", "--case", str(cpath), "--out", str(out)])
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert r["status"] == "partial", r["status"]
    assert any(u.get("kind") == "raster_requires_image_model" for u in r["uncertainties"])
    assert (out / "assets" / "mixer_icon.png").is_file()
    svg_txt = (out / "figures" / "fig-hybrid.svg").read_text(encoding="utf-8")
    assert '<image ' in svg_txt and 'data-node-id="n1"' in svg_txt and 'href="assets/mixer_icon.png"' in svg_txt
    prompts = json.loads((out / "prompt_specs.json").read_text(encoding="utf-8"))
    assert len(prompts["figure_prompts"]) == 2
    rep = validate_output.validate_dir(out, cpath)
    assert rep["valid"], rep
    return "hybrid SVG+<image> preserved data-node-id & asset copy; raster-only JPEG inspected honestly with prompt_specs & partial status"


def test_dynamic_output_contract_and_adversarial(tmp):
    case = {
        "case_id": "contract-adv",
        "assets": [
            {"asset_id": "used_a", "role": "Sensor A"},
            {"asset_id": "ghost_asset", "role": "Unmapped declared asset"},
        ],
        "mapping": [],
        "style": {"font_family": "Noto Sans CJK SC, Arial", "palette": ["#0072B2", "#E69F00"]},
        "figures": [
            {
                "figure_id": "fig-cn & <special>",
                "title": "低温 & 高压 <实验>",
                "orientation": "unknown-orientation",
                "nodes": [
                    {"label": "非常非常长的中文字段标签用于测试自动换行与特殊字符转义 & < >"},
                    {"id": "n2", "label": "Node <2>", "asset_id": "used_a"},
                ],
            },
            {
                "figure_id": "fig-png-req",
                "title": "PNG required",
                "required_outputs": ["svg", "png"],
                "nodes": [{"id": "n1", "label": "Only node", "asset_id": "used_a"}],
            },
        ],
        "output_contract": {
            "type": "object",
            "required": [
                "case_id",
                "unified_figures",
                "reusable_config",
                "style_path",
                "consistency_report",
                "mystery_vendor_score",
            ],
            "properties": {
                "case_id": {"type": "string"},
                "unified_figures": {"type": "array"},
                "reusable_config": {"type": "object"},
                "style_path": {"type": "string"},
                "consistency_report": {"type": "object"},
                "mystery_vendor_score": {"type": "number"},
                "optional_notes": {"type": "string"},
            },
        },
    }
    cpath = Path(tmp) / "adv_case.json"
    out = Path(tmp) / "adv_out"
    write_json(cpath, case)
    run_cli(["build", "--case", str(cpath), "--out", str(out)])
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert r["status"] == "partial", r
    assert isinstance(r["unified_figures"], list) and len(r["unified_figures"]) == 2
    assert isinstance(r["reusable_config"], dict) and r["style_path"] == "style.json"
    assert r["mystery_vendor_score"] is None
    assert any(u.get("kind") == "output_contract_field_unbound" and u.get("field") == "mystery_vendor_score"
               for u in r["uncertainties"])
    assert any(u.get("kind") == "unmapped_asset" and u.get("asset_id") == "ghost_asset"
               for u in r["uncertainties"])

    # Verify XML escaping + wrapped CJK text still passes validate_output cleanly!
    rep = validate_output.validate_dir(out, cpath)
    assert rep["valid"], rep
    svg_text = "".join(p.read_text(encoding="utf-8") for p in sorted((out / "figures").glob("*.svg")))
    assert "&lt;special&gt;" in svg_text and "&amp;" in svg_text and "<tspan" in svg_text
    return "JSON Schema output_contract bound known fields & left unknown null honestly; CJK wrapping, XML escaping, unmapped gap & PNG honesty passed"


def test_existing_svg_build_and_cross_figure_drift(tmp):
    """Verify build auto-fixes source_svg + CSS + matplotlib inputs, and audit catches cross-figure role/panel drift."""
    src_svg = Path(tmp) / "legacy_fig.svg"
    src_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="420" height="200">'
        '<rect x="0" y="0" width="420" height="200" fill="#F9F9F9"/>'
        '<text x="20" y="30" font-family="Times New Roman" font-size="18" fill="#333333" data-panel-label="(a)">(a)</text>'
        '<circle cx="90" cy="100" r="22" fill="#AA1199" stroke="#444444" stroke-width="2.7" '
        'data-node-id="n1" data-asset-id="mixer" data-shape="circle"/>'
        '<text x="90" y="150" font-family="Times New Roman" font-size="11" fill="#333333">Legacy Reactor</text>'
        '</svg>\n',
        encoding="utf-8",
    )
    src_css = Path(tmp) / "legacy.css"
    src_css.write_text(".lbl { color: #AA1199; font-family: Georgia; font-size: 18px; }\n", encoding="utf-8")
    src_py = Path(tmp) / "legacy_plot.py"
    src_py.write_text(
        "import matplotlib.pyplot as plt\n"
        "plt.plot([0, 1], [1, 2], color='#AA1199', lw=2.8)\n"
        "plt.savefig('out.svg')\n",
        encoding="utf-8",
    )
    case = {
        "case_id": "existing-svg-unify",
        "palette_preset": "okabe-ito",
        "assets": [{"asset_id": "mixer", "role": "Mixer"}],
        "mapping": [{"asset_id": "mixer", "semantic_role": "Mixer", "shape": "circle", "palette_index": 0}],
        "existing_css_files": [str(src_css)],
        "existing_matplotlib_files": [str(src_py)],
        "figures": [{"figure_id": "fig-legacy", "title": "Legacy unified", "source_svg": str(src_svg)}],
    }
    cpath = Path(tmp) / "legacy_case.json"
    out = Path(tmp) / "legacy_out"
    write_json(cpath, case)
    run_cli(["build", "--case", str(cpath), "--out", str(out)])
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert r["status"] == "success", r
    assert len(r["drift_fixes"]) == 3 and all(fx["after_drift_count"] == 0 for fx in r["drift_fixes"]), r["drift_fixes"]
    rep = validate_output.validate_dir(out, cpath)
    assert rep["valid"], rep
    unified_svg = (out / "figures" / "fig-legacy.svg").read_text(encoding="utf-8")
    assert "Legacy Reactor" in unified_svg and 'data-panel-label="A"' in unified_svg and "#0072B2" in unified_svg

    # Now intentionally craft two SVGs with conflicting role rendering & mixed panel label conventions -> audit must fail!
    f1 = Path(tmp) / "conflict1.svg"
    f2 = Path(tmp) / "conflict2.svg"
    f1.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="150">'
        '<text x="15" y="25" font-family="Arial" font-size="15" fill="#222222" data-panel-label="A">A</text>'
        '<circle cx="80" cy="80" r="20" fill="#0072B2" stroke="#222222" stroke-width="1.5" '
        'data-node-id="n1" data-asset-id="mixer" data-shape="circle"/></svg>\n',
        encoding="utf-8",
    )
    f2.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="150">'
        '<text x="15" y="25" font-family="Arial" font-size="15" fill="#222222" data-panel-label="(b)">(b)</text>'
        '<rect x="60" y="60" width="40" height="40" fill="#E69F00" stroke="#222222" stroke-width="1.5" '
        'data-node-id="n1" data-asset-id="mixer" data-shape="rect"/></svg>\n',
        encoding="utf-8",
    )
    aud = run_cli(["audit", "--style", str(out / "style.json"), "--files", str(f1), str(f2)], expect_ok=False)
    assert aud.returncode == 1
    aud_doc = json.loads(aud.stdout)
    kinds = {e["kind"] for e in aud_doc["series_consistency"]["errors"]}
    assert "cross_figure_role_drift" in kinds and "mixed_panel_label_conventions" in kinds, aud_doc
    return "build auto-fixed source_svg/CSS/matplotlib to 0 drift; audit caught cross_figure_role_drift & mixed_panel_label_conventions"


def test_package_hygiene(tmp):
    rep = validate_output.check_package(ROOT)
    assert rep["valid"], rep
    assert rep["file_count"] <= 48, rep
    assert rep["total_bytes"] < int(1.8 * 1024 * 1024), rep
    return f"package valid: {rep['file_count']} UTF-8 text files (<=48), {rep['total_bytes']} bytes (<1.8MB), 0 cache/binary/symlink/secrets"


def main():
    tests = [
        ("series_build_and_reuse", test_series_build_and_incremental_reuse),
        ("cvd_accessibility_and_scales", test_colorblind_accessibility_and_scale_mismatch),
        ("extract_audit_fix_svg_css_mpl", test_extract_audit_and_fix_svg_css_matplotlib),
        ("hybrid_assets_and_honest_raster", test_hybrid_asset_embedding_and_honest_raster_handling),
        ("dynamic_contract_and_adversarial", test_dynamic_output_contract_and_adversarial),
        ("existing_svg_build_and_cross_drift", test_existing_svg_build_and_cross_figure_drift),
        ("package_hygiene", test_package_hygiene),
    ]
    passed, failures = 0, []
    with tempfile.TemporaryDirectory(prefix="seriestest-") as tmp:
        for name, fn in tests:
            sub = Path(tmp) / name
            sub.mkdir()
            try:
                msg = fn(sub)
                print(f"PASS {name}: {msg}")
                passed += 1
            except Exception as exc:
                print(f"FAIL {name}: {exc}")
                failures.append(name)
    print(f"RESULT {passed}/{len(tests)} passed")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
