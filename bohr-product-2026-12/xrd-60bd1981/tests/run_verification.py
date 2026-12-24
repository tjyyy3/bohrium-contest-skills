"""Offline regression suite. Supply the unmodified v2 示例图稿包 via --example."""
import argparse
import copy
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from lxml import etree as ET
from PIL import Image

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))
import fix_figure as fixer
from xrdskill.svg import prop, put, read_label, size

PY = [sys.executable, "-B", "-X", "utf8"]
ARTIFACTS = {"figure.svg", "figure.png", "issues.json"}


def node(root, gid, tag="text"):
    return next(root.find(f".//*[@id='{gid}']").iter("{*}" + tag))


def invariants(root):
    return (dict(root.attrib), root.xpath("//@id"), len(root.findall(".//{*}text")),
            [(e.get("d"), e.get("transform"), prop(e, "stroke-width"))
             for e in root.iter("{*}path")])


def run_cli(pack, out, *flags, ok=True):
    result = subprocess.run(PY + [str(PACKAGE / "fix_figure.py"), str(pack), str(out), *flags],
                            capture_output=True, cwd=out.parent, timeout=120)
    if (result.returncode == 0) != ok:
        raise AssertionError(result.stderr.decode("utf-8", "replace"))
    if ok:
        assert {f.name for f in out.iterdir()} == ARTIFACTS
        return json.loads((out / "issues.json").read_bytes())


class Verification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="xrd tests ")
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.base = Path(cls.tmp.name)
        cls.fixed = cls.base / "修复 输出"
        cls.data = json.loads((example / "data.json").read_bytes())
        cls.raw = (example / "figure.svg").read_bytes()
        cls.issues = run_cli(example, cls.fixed)
        cls.clean = (cls.fixed / "figure.svg").read_bytes()

    def setUp(self):
        self.root = ET.fromstring(self.clean)
        self.payload = copy.deepcopy(self.data)

    def expect(self, expected, raw=None):
        if raw is None:
            raw = ET.tostring(self.root, encoding="utf-8")
        fixed, issues = fixer.repair(self.payload, raw)
        self.check_issues(issues, expected)
        result = ET.fromstring(fixed)
        self.assertEqual(invariants(ET.fromstring(raw)), invariants(result))
        self.assertEqual(fixer.repair(self.payload, fixed), (fixed, []))
        return result

    def check_issues(self, issues, expected):
        self.assertCountEqual([i["element"] for i in issues], expected, str(issues))
        for i in issues:
            self.assertEqual(set(i), {"element", "problem", "fix"})
            self.assertTrue(all(isinstance(v, str) and v.strip() for v in i.values()))

    def test_source_integrity(self):
        manifest = example.parents[3] / "public-manifest.json"
        if manifest.exists():
            self.assertEqual(hashlib.sha256(manifest.read_bytes()).hexdigest(),
                             "caa7946fc031c10604229a26cd1dd5e4afa6dcf0342052dac50350f0a4ca94ee")
            for resource in json.loads(manifest.read_bytes())["resources"]:
                raw = (manifest.parent / resource["staged_path"]).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), resource["sha256"])
                self.assertEqual(len(raw), resource["size"])

    def test_public_contract(self):
        self.check_issues(self.issues, ["plabel-3-2", "card-3", "panel-a", "panel-b", "figure.png"])
        before = ET.fromstring(self.raw)
        self.assertEqual(invariants(before), invariants(self.root))
        self.assertEqual(len(self.root.xpath("//@id")), 81)
        self.assertEqual(len(self.root.findall(".//{*}text")), 29)
        self.assertEqual(node(self.root, "card-3").text, "In₂O₃ PDF#71-2194")
        self.assertEqual(node(self.root, "plabel-3-2").text, "51.0")
        for panel in "ab":
            self.assertEqual(size(node(self.root, "panel-" + panel)), 8)
        for text in self.root.iter("{*}text"):
            self.assertTrue(6 <= size(text) <= 8)
        for group in before.iter("{*}g"):
            gid = group.get("id", "")
            if re.fullmatch(r"curve-.*|leghandle-.*|sticks-.*", gid):
                self.assertEqual(ET.tostring(group), ET.tostring(self.root.find(f".//*[@id='{gid}']")))
            if gid and group.find("{*}text") is not None and gid not in {i["element"] for i in self.issues}:
                self.assertEqual(ET.tostring(group), ET.tostring(self.root.find(f".//*[@id='{gid}']")))

    def test_reference_png(self):
        ref = self.base / "reference.png"
        subprocess.run(PY + [str(example / "tools/svg2png.py"), str(self.fixed / "figure.svg"),
                             str(ref), "600"], check=True, timeout=120)
        with Image.open(ref) as a, Image.open(self.fixed / "figure.png") as b:
            self.assertEqual(a.size, b.size)
            self.assertEqual(a.tobytes(), b.tobytes())
            self.assertEqual(a.info["dpi"], b.info["dpi"])
            self.assertGreaterEqual(min(b.info["dpi"]), 300)
            self.assertLessEqual(abs(b.width - b.info["dpi"][0] * 8.3 / 2.54), 1)
            print("public pixels", b.size, b.info["dpi"], "cm", b.width * 2.54 / b.info["dpi"][0])

    def test_public_coordinates(self):
        for i, sample in enumerate(self.data["samples"], 1):
            for p in "ab":
                lo, hi = self.data["panels"][p]["x_range"]
                line = node(self.root, f"curve-{p}{i}", "path")
                clip = line.get("clip-path")[5:-1]
                rect = node(self.root, clip, "rect")
                x0, w = float(rect.get("x")), float(rect.get("width"))
                xy = [tuple(map(float, pair)) for pair in re.findall(r"[ML] (\S+) (\S+)", line.get("d"))]
                angles = [v for v in sample["two_theta"] if lo <= v <= hi]
                self.assertEqual(len(angles), len(xy))
                for (x, _), angle in zip(xy, angles):
                    self.assertAlmostEqual(x, x0 + w * (angle - lo) / (hi - lo), places=5)
                if p == "a":
                    for j, peak in enumerate(sample["peaks"], 1):
                        label = node(self.root, f"plabel-{i}-{j}")
                        self.assertEqual(label.text, f"{peak:.1f}")
                        x = x0 + w * (peak - lo) / (hi - lo)
                        self.assertAlmostEqual(float(label.get("x")), x, places=5)
                        self.assertLess(float(label.get("y")), min(y for t,y in xy if abs(t-x)<1))
                    if "card" in sample:
                        card = sample["card"]
                        sticks = self.root.find(f".//*[@id='sticks-{i}']").findall("{*}path")
                        self.assertEqual(len(sticks), len(card["two_theta"]))
                        scales = []
                        for stick, theta, intensity in zip(sticks, card["two_theta"], card["intensity"]):
                            x, y, u, v = map(float, re.findall(r"[\d.]+", stick.get("d")))
                            self.assertAlmostEqual(x, x0 + w * (theta-lo)/(hi-lo), places=5)
                            self.assertEqual(x, u)
                            scales.append((y-v) / intensity)
                        self.assertLess(max(scales)-min(scales), .00001)

    def test_cli_clean(self):
        pack = self.base / "第二遍"
        pack.mkdir()
        for name in ("figure.svg", "figure.png", "data.json"):
            (pack / name).write_bytes(((example if name == "data.json" else self.fixed) / name).read_bytes())
        out = self.base / "second"
        self.assertEqual(run_cli(pack, out), [])
        self.assertEqual((out / "figure.svg").read_bytes(), self.clean)
        self.assertEqual((out / "figure.png").read_bytes(), (pack / "figure.png").read_bytes())

    def test_peaks_and_names(self):
        for gid in ("plabel-1-1", "name-2", "legend-3", "panel-b"):
            node(self.root, gid).text = "wrong"
        r = self.expect(["plabel-1-1", "name-2", "legend-3", "panel-b"])
        self.assertEqual(node(r, "legend-3").text, "ar-air")

    def test_fonts(self):
        put(node(self.root, "ylabel-b"), "font-size", "4pt")
        e = node(self.root, "panel-a")
        e.attrib.pop("style")
        e.getparent().set("font-size", "10")
        put(node(self.root, "xtick-a1"), "font-size", "6px")
        r = self.expect(["panel-a", "ylabel-b"])
        self.assertEqual(size(node(r, "ylabel-b")), 6)

    def test_card_number(self):
        node(self.root, "card-3").text = "In₂O₃ PDF#₇₁-₂₁₉₄"
        self.assertEqual(node(self.expect(["card-3"]), "card-3").text, "In₂O₃ PDF#71-2194")

    def test_formulas(self):
        for name, sub in [("Co9S8", "Co₉S₈"), ("LiNi0.5Mn1.5O4", "LiNi₀.₅Mn₁.₅O₄"),
                          ("CoS1.097", "CoS₁.₀₉₇"), ("A1 & X2", "A1 & X2"), ("Batch12", "Batch12")]:
            with self.subTest(name=name):
                self.payload["samples"][0]["name"] = name
                for gid in ("name-1", "legend-1"):
                    node(self.root, gid).text = name
                r = self.expect(["name-1", "legend-1"] if name != sub else [])
                self.assertEqual(node(r, "name-1").text, sub)

    def test_tspan(self):
        e = node(self.root, "card-3")
        e.text = "In"
        for digit, tail in [("2", "O"), ("3", " PDF#71-2194")]:
            child = ET.SubElement(e, e.tag.replace("text", "tspan"), id="part" + digit,
                                  style="font-size: 70%; baseline-shift: sub")
            child.text, child.tail = digit, tail
        self.expect([])
        child.tail = " PDF#00-0000"
        r = self.expect(["card-3"])
        self.assertEqual(read_label(node(r, "card-3"))[0], "In₂O₃ PDF#71-2194")

    def test_colors(self):
        put(node(self.root, "curve-b1", "path"), "stroke", "#f00")
        put(node(self.root, "leghandle-2", "path"), "stroke", "blue")
        put(node(self.root, "name-2"), "fill", "#000")
        put(node(self.root, "legend-3"), "fill", "red")
        sticks = self.root.find(".//*[@id='sticks-3']")
        for e in list(sticks)[1::2]:
            put(e, "stroke", "#aaa")
        put(node(self.root, "card-3"), "fill", "rgb(31,119,180)")
        r = self.expect(["curve-b1", "leghandle-2", "name-2", "legend-3", "sticks-3"])
        self.assertTrue(all(prop(e, "stroke") == "#1f77b4" for e in r.find(".//*[@id='sticks-3']")))

    def test_ticks(self):
        node(self.root, "xtick-a1").text = "20.0"
        node(self.root, "xtick-b2").text = "oops"
        node(self.root, "xtick-a3").set("x", "16")
        node(self.root, "xlabel-a").text = "2θ / °"
        r = self.expect(["xtick-a3", "xtick-b2"])
        self.assertEqual(node(r, "xtick-b2").text, "30")
        self.assertEqual(node(r, "xlabel-a").text, "2θ / °")

    def test_alignment(self):
        for gid in ("name-1", "plabel-1-1", "legend-2", "card-3"):
            e = node(self.root, gid)
            e.set("x", "-30" if gid == "card-3" else "60")
            e.set("y", "60")
        r = self.expect(["name-1", "plabel-1-1", "legend-2", "card-3"])
        self.assertAlmostEqual(float(node(r, "plabel-1-1").get("x")), 60.873184, places=5)
        self.assertGreaterEqual(float(node(r, "card-3").get("x")), 0)

    def test_stick_collision(self):
        node(self.root, "card-3").set("y", "156")
        r = self.expect(["card-3"])
        self.assertLess(float(node(r, "card-3").get("y")), 150.5)

    def test_combined_defect(self):
        e = node(self.root, "name-1")
        e.text = "invalid"
        put(e, "fill", "red")
        put(e, "font-size", "11px")
        r = self.expect(["name-1"])
        self.assertEqual(size(node(r, "name-1")), 8)

    def test_png_input(self):
        for dpi, w, bad in [((300, 300), 981, False), ((600, 72), 1961, True),
                            ((600, 600), 1953, True), ((150, 150), 491, True), (None, 981, True)]:
            stream = io.BytesIO()
            Image.new("RGB", (w, 8)).save(stream, "PNG", **({"dpi": dpi} if dpi else {}))
            self.assertEqual(bool(fixer.png_problems(stream, 8.3)), bad)
        self.assertTrue(fixer.png_problems(io.BytesIO(b"broken"), 8.3))

    def test_double_column_namespace(self):
        self.payload = dict(column="double", width_cm=17.1,
                            panels={p: {"x_range": [10, 11]} for p in "ab"},
                            samples=[dict(name="A1", two_theta=[10, 10.5, 11],
                                          intensity=[0, 4, 0], peaks=[10.5])])
        raw = b"""<s:svg xmlns:s='http://www.w3.org/2000/svg' width='484.724409pt'
            height='110pt' viewBox='0 0 484.724409 110' stroke-linejoin='round'>
          <s:g font-size='7px'>
            <s:g id='curve-a1'><s:path d='M20 75 L200 40 L380 75' style='fill:none;stroke:#0a0;stroke-width:0.7'/></s:g>
            <s:g id='curve-b1'><s:path d='M20 90 L200 85 L380 90' stroke='rgb(0,170,0)' fill='none'/></s:g>
            <s:g id='plabel-1-1'><s:g/><s:text x='77' y='42'>10.7</s:text></s:g>
            <s:g id='xtick-a1'><s:text x='110' y='104'>10.0</s:text></s:g>
            <s:g id='name-1' fill='#00aa00'><s:text x='376' y='65' text-anchor='end'>A1</s:text></s:g>
          </s:g>
        </s:svg>"""
        r = self.expect(["plabel-1-1", "xtick-a1"], raw)
        self.assertEqual(node(r, "xtick-a1").text, "10.25")
        self.assertEqual(node(r, "plabel-1-1").text, "10.5")
        img = fixer.render(ET.tostring(r), 17.1, 600)
        with Image.open(io.BytesIO(img)) as png:
            self.assertGreaterEqual(min(png.info["dpi"]), 300)
            self.assertLess(abs(png.width - 17.1 * 600 / 2.54), 1)
            self.assertLess(png.convert("L").getextrema()[0], 240)

    def test_bad_xml(self):
        with self.assertRaises(ET.XMLSyntaxError):
            fixer.repair(self.payload, b"<svg><g></svg>")

    def test_missing_element(self):
        group = self.root.find(".//*[@id='name-2']")
        group.getparent().remove(group)
        self.expect([])

    def test_text_overlap(self):
        card = node(self.root, "card-3")
        peak = node(self.root, "plabel-3-2")
        for key in "xy":
            card.set(key, peak.get(key))
        r = self.expect(["card-3"])
        self.assertNotEqual(node(r, "card-3").get("y"), peak.get("y"))

    def test_invalid_input(self):
        pack = self.base / "invalid"
        pack.mkdir()
        out = self.base / "invalid-out"
        (pack / "figure.svg").write_bytes(self.raw)
        for bad in (b"{}", b"{", b"[]"):
            (pack / "data.json").write_bytes(bad)
            run_cli(pack, out, ok=False)
            self.assertFalse(out.exists())
        run_cli(example, out, "--dpi", "150", ok=False)

    def test_renderer_failure(self):
        out = self.base / "failure"
        with mock.patch.object(fixer.mu, "open", side_effect=RuntimeError("test render error")):
            self.assertNotEqual(fixer.main([str(example), str(out)]), 0)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--example", required=True, type=Path)
    example = parser.parse_args().example.resolve()
    unittest.main(argv=[sys.argv[0]], verbosity=2)
