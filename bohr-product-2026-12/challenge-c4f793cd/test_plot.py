"""Run with python -B -X utf8 test_plot.py <scratch> [public-example-dir]."""
import csv
import itertools
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import time
import unittest
from urllib.parse import quote
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image
from scipy.stats import t
import make_plot as plot

BASE = dict(columns=dict(group="arm", unit="subject ID", technical="well", value="µg/mL"),
            groups=["Drug + PBS", "B", "A"], paired=False, scale="linear",
            error_bar="SEM", width_cm=5.5, unit_name="donors", y_label="Signal (µg/mL)")


def fixture(name, design, rows, sep=","):
    folder = ROOT/name
    folder.mkdir(exist_ok=True, parents=True)
    (folder/"design.json").write_text(json.dumps(design, ensure_ascii=False), encoding="utf-8-sig")
    with (folder/"raw.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=sep)
        writer.writerow(["plate", " µg/mL ", "subject ID", "arm ", "well"])
        for group, unit, well, value in rows:
            writer.writerow(["P,1", value, unit, f" {group} ", well])
    return folder


def xy(element):
    mark = element.find(".//{*}use")
    return float(mark.get("x")), float(mark.get("y"))


def vertices(element):
    path = element.find(".//{*}path").get("d")
    return np.array(re.findall(r"[-+]?(?:\d*\.?\d+)(?:[eE][-+]?\d+)?", path), float).reshape(-1, 2)


class Tests(unittest.TestCase):
    def check_layout(self, fig):
        fig.set_dpi(600)
        fig.canvas.draw()
        ax = fig.axes[0]
        boxes = []
        for lab in [*ax.get_xticklabels(), *ax.get_yticklabels(), ax.yaxis.label, *ax.texts]:
            self.assertTrue(6 <= lab.get_fontsize() <= 8)
            box = lab.get_window_extent(fig.canvas.get_renderer())
            self.assertTrue(fig.bbox.contains(box.x0, box.y0) and fig.bbox.contains(box.x1, box.y1),
                            (lab.get_text(), box.bounds))
            for prev, other in boxes:
                self.assertFalse(box.overlaps(prev), (lab.get_text(), other))
            boxes.append((box, lab.get_text()))
        marks = []
        for line in ax.lines:
            gid = line.get_gid()
            marker = gid.startswith(("pts", "mean"))
            radius = (line.get_markersize()+line.get_markeredgewidth())/2 if marker else .5
            radius *= 600/72
            for x, y in ax.transData.transform(line.get_xydata()):
                self.assertTrue(ax.bbox.contains(x-radius, y-radius) and ax.bbox.contains(x+radius, y+radius), gid)
                if marker:
                    for xx, yy, rr in marks:
                        self.assertGreaterEqual(math.hypot(x-xx, y-yy), radius+rr-1e-5)
                    marks.append((x, y, radius))

    def verify(self, folder, data, cli=False):
        raw, spec = folder/"raw.csv", folder/"design.json"
        d = json.loads(spec.read_text(encoding="utf-8-sig"))
        out = ROOT/("output-" + folder.name)
        start = time.monotonic()
        if cli:
            run = subprocess.run([sys.executable, "-B", "-X", "utf8", str(Path(plot.__file__).resolve()),
                                  str(raw), str(spec), str(out)], capture_output=True, encoding="utf-8", timeout=120)
            self.assertEqual(run.returncode, 0, run.stderr)
            info = json.loads(run.stdout)
        else:
            info = plot.make_plot(raw, spec, out)
        elapsed = time.monotonic()-start
        self.assertLess(elapsed, 120)
        print(f"{folder.name} {elapsed:.2f}s", flush=True)
        units, log, tech = plot.aggregate(plot.load_rows(raw, d), d)
        fig, _, _ = plot.make_figure(d, units, log, tech)
        try:
            self.check_layout(fig)
        finally:
            plot.plt.close(fig)
        self.assertEqual(info, dict(groups={g: len(v) for g, v in data.items()}, scale=d["scale"], paired=d["paired"]))
        self.assertEqual({p.name for p in out.iterdir()}, {"figure.svg", "figure.png", "caption.txt"})
        with Image.open(out/"figure.png") as png:
            self.assertEqual(png.format, "PNG")
            np.testing.assert_allclose(png.info["dpi"], (600, 600), atol=.01)
            self.assertAlmostEqual(png.width/600*2.54, d["width_cm"], delta=.005)
            self.assertLessEqual(png.height/600*2.54, 8)
            png.verify()
        caption = (out/"caption.txt").read_text(encoding="utf-8")
        self.assertIn("geometric mean" if log else "arithmetic mean", caption)
        self.assertIn(d["unit_name"], caption)
        self.assertIn("Each blue point", caption)
        self.assertEqual(re.findall(r"\b(?:SD|SEM|95% CI)\b", caption),
                         [{"CI95": "95% CI"}.get(d["error_bar"], d["error_bar"])])
        self.assertEqual("technical replicates" in caption, d["columns"]["technical"] is not None)
        self.assertEqual("log10" in caption, d["scale"] == "log")
        self.assertEqual("excluded entirely" in caption, d["paired"])
        self.assertEqual("Lines connect" in caption, d["paired"] and len(data)>1)
        self.assertNotRegex(caption, r"(?i)p\s*[<=]|significan|median|IQR")
        svg = ET.parse(out/"figure.svg").getroot()
        self.assertAlmostEqual(float(svg.get("width")[:-2])*2.54/72, d["width_cm"], places=5)
        self.assertLessEqual(float(svg.get("height")[:-2])*2.54/72, 8)
        ids = [e.get("id") for e in svg.iter() if e.get("id")]
        self.assertEqual(len(set(ids)), len(ids))
        elements = {e.get("id"): e for e in svg.iter() if e.get("id")}
        texts = svg.findall(".//{*}text")
        for elem in texts:
            self.assertIn("Arial", elem.get("style"))
            self.assertRegex(elem.get("style"), r"\b[678](?:\.0+)?px\b")
        self.assertIn(d["y_label"], [e.text for e in texts])
        xs = []
        for i, group in enumerate(d["groups"], 1):
            tick = elements[f"xtick_{i}"]
            self.assertEqual(tick.find(".//{*}text").text, group)
            xs.append(xy(tick)[0])
        self.assertTrue(all(x < y for x, y in zip(xs, xs[1:])))
        counts = [e for e in texts if re.fullmatch(r"n = \d+", e.text or "")]
        self.assertEqual([e.text for e in counts], [f"n = {len(data[g])}" for g in d["groups"]])
        np.testing.assert_allclose([float(e.get("x")) for e in counts], xs, atol=1e-5)
        # Derive the y map from printed tick labels and their SVG positions.
        yticks = [e for k, e in elements.items() if k.startswith("ytick_")]
        self.assertGreaterEqual(len(yticks), 2)
        vals = np.array([float(e.find(".//{*}text").text) for e in yticks])
        if log:
            vals = np.log10(vals)
        ys = np.array([xy(e)[1] for e in yticks])
        ratio = (ys[-1]-ys[0])/(vals[-1]-vals[0])
        self.assertLess(ratio, 0)

        def screen(v):
            return ys[0] + (np.asarray(v)-vals[0])*ratio

        np.testing.assert_allclose(screen(vals), ys, atol=.001, rtol=0)
        points, expected = [], set()
        pitch = xs[1]-xs[0] if len(xs)>1 else float(svg.get("width")[:-2])
        for i, group in enumerate(d["groups"]):
            values = [np.log10(w).mean() if log else np.mean(w) for w in data[group]]
            n = len(values)
            self.assertIn(f"{group} n = {n}", caption)
            pts = []
            for j, v in enumerate(values):
                gid = f"pts-{i}-{quote(sorted(units[group])[j], safe='')}"
                expected.add(gid)
                x, y = xy(elements[gid])
                self.assertLess(abs(x-xs[i]), 0.5*pitch)
                self.assertAlmostEqual(y, screen(v), delta=.001)
                pts.append((x, y))
            points.append(pts)
            if n:
                mean = np.mean(values)
                expected.add(f"mean-{i}")
                np.testing.assert_allclose(xy(elements[f"mean-{i}"]), [xs[i], screen(mean)], atol=.001)
            if n >= 2:
                sd = np.std(values, ddof=1)
                half = {"SD": sd, "SEM": sd/np.sqrt(n),
                        "CI95": t.interval(.95, n-1)[1]*sd/np.sqrt(n)}[d["error_bar"]]
                expected.add(f"err-{i}")
                bar = vertices(elements[f"err-{i}"])
                np.testing.assert_allclose(bar[:, 0], xs[i], atol=.001)
                np.testing.assert_allclose(bar[:, 1], screen([mean-half, mean+half]), atol=.001, rtol=0)
        if d["paired"] and len(points)>1:
            for j, path in enumerate(zip(*points)):
                gid = "pair-" + quote(sorted(units[d["groups"][0]])[j], safe="")
                expected.add(gid)
                np.testing.assert_allclose(vertices(elements[gid]), path, atol=.00001)
        self.assertEqual({k for k in ids if k.startswith(("pts", "mean", "err", "pair"))}, expected)

    def test_matrix(self):
        for k, (scale, paired, error) in enumerate(itertools.product(
                ["linear", "log"], [False, True], ["SD", "SEM", "CI95"])):
            name = f"{scale}-{paired}-{error}"
            with self.subTest(name=name):
                tech = k % 2 == 0
                d = dict(BASE, scale=scale, paired=paired, error_bar=error,
                         columns=dict(BASE["columns"], technical="well" if tech else None))
                data, rows = {}, [("QC", "a", 1, "bad")]
                for i, g in enumerate(d["groups"]):
                    data[g] = []
                    for j, u in enumerate(["01", "1", "a b", "a+b", "鼠"]):
                        if j == 4 and i == 1:
                            rows.append((g, u, 1, "NA"))
                            continue
                        wells = [float((i+1)*(j+1)**2)]
                        if tech:
                            wells.extend([2., 3., 40.][:j % 3 + 1])
                        if j != 4 or not paired:
                            data[g].append(wells)
                        for well, value in enumerate(wells):
                            rows.append((g, u, well, f"{value:e}"))
                    rows.extend([(g, "NA", 1, 999), (g, "", 1, 88), (g, "x", 1, "nan"),
                                 (g, "x", 2, ""), (g, "01", 7, "Inf")])
                    if tech:
                        rows.extend([(g, "01", 0, i+1), (g, "x", "", 77)])
                    if scale == "log":
                        rows.extend([(g, "x", 1, 0), (g, "x", 2, -1)])
                self.verify(fixture(name, d, reversed(rows), [",", ";", "\t"][k%3]), data)

    def test_extremes(self):
        cases = {
            "ties": ("log", [[2.1]*10]*6),
            "wide": ("log", [[1e-8, 1, 1e8]]*3),
            "near": ("log", [[2.11, 2.12, 2.13], [2.10, 2.11, 2.14]]),
            "empty": ("linear", [[], [0], [-5, 0, 5]]),
            "none": ("log", [[], []]),
            "constant": ("linear", [[0]*10]*6),
            "tiny": ("linear", [[1e-8, 2e-8, 5e-8], [3e-8, 1e-8]]),
        }
        for name, (scale, series) in cases.items():
            with self.subTest(name=name):
                groups = ["VeryLongConditionName-"+str(i) for i in range(len(series))]
                d = dict(BASE, groups=groups, paired=name in ("ties", "wide", "none"),
                         scale=scale, error_bar="CI95")
                data = {g: [[v] for v in vals] for g, vals in zip(groups, series)}
                rows = [(g, j, 1, w[0]) for g in groups for j, w in enumerate(data[g])]
                self.verify(fixture(name, d, rows), data)

    def test_invalid(self):
        for change in [dict(scale="ln"), dict(error_bar="IQR"), dict(paired="false"),
                       dict(groups=["a", " a"]), dict(width_cm=0), dict(columns={})]:
            folder = fixture("bad", dict(BASE, **change), [])
            with self.assertRaises(ValueError):
                plot.load_design(folder/"design.json")
        folder = fixture("conflict", BASE, [("A", 1, 1, 2), ("A", 1, 1, 3)])
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            plot.aggregate(plot.load_rows(folder/"raw.csv", BASE), BASE)
        d = dict(BASE, columns=dict(BASE["columns"], technical=None))
        units, _, _ = plot.aggregate(plot.load_rows(folder/"raw.csv", d), d)
        self.assertEqual(units["A"], {"1": 2.5})
        for text in ["arm,subject ID,well,wrong", "arm,subject ID,well,µg/mL,µg/mL",
                     "arm,subject ID,well,µg/mL\nA,1,1,2 mg"]:
            raw = ROOT/"bad.csv"
            raw.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                plot.load_rows(raw, BASE)

    def test_statistics(self):
        self.assertAlmostEqual(plot.error_of([0, 2], "CI95"), 12.706204736, places=7)
        self.assertAlmostEqual(plot.error_of([0, 2], "SD"), math.sqrt(2))
        self.assertEqual(plot.error_of([2.1]*10, "SD"), 0)
        self.assertIsNone(plot.error_of([1], "SEM"))
        s = plot.group_stats([0, 2], "SEM", True)
        np.testing.assert_allclose([s["lo"], s["center"], s["hi"]], [1, 10, 100])

    def test_public(self):
        data = {}
        with (EXAMPLE/"raw.csv").open(encoding="utf-8-sig", newline="") as f:
            for rec in csv.DictReader(f):
                mice = data.setdefault(rec["treatment"], {})
                mice.setdefault(rec["mouse"], []).append(float(rec["IL6_pg_mL"]))
        self.assertEqual([len(v) for v in data.values()], [6, 6, 6])
        self.verify(EXAMPLE, {g: [v[u] for u in sorted(v)] for g, v in data.items()}, cli=True)


if __name__ == "__main__":
    ROOT = Path(sys.argv[1]).resolve()
    EXAMPLE = Path(sys.argv[2]).resolve() if len(sys.argv)>2 else None
    if ROOT.is_relative_to(Path(__file__).resolve().parent):
        sys.exit("Use a scratch directory outside the package")
    ROOT.mkdir(parents=True, exist_ok=True)
    plot.setup_rc()
    if EXAMPLE is None:
        del Tests.test_public
    unittest.main(argv=[sys.argv[0]], verbosity=2)
