"""Adversarial synthetic fixtures, isolated from the submission directory."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, PngImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import g03_tools
import g03_svg
from g03_inputs import sha256


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class Adversarial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.b = self.root / "v1.png"
        self.f = self.root / "figure.png"
        self.im = Image.new("RGBA", (10, 8), (10, 20, 30, 128))
        self.im.putpixel((2, 2), (0, 0, 0, 255))
        self.im.putpixel((0, 0), (1, 2, 3, 0))
        self.im.save(self.b)
        self.first = self.root / "r1.json"
        self.box = "1,1,4,4"
        self.case = self.root / "case.json"
        self.oc = dict(figure="figure.png", comparison="before_after.png", changes="changes.md")
        write(self.case, dict(case_id="G03", output_contract=self.oc))

    def cli(self, *args, fail=False, svg=False):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = (g03_svg if svg else g03_tools).main(list(map(str, args)))
        self.assertEqual(rc, int(fail), (args, out.getvalue(), err.getvalue()))
        if out.getvalue() and not svg:
            return json.loads(out.getvalue())

    def first_edit(self):
        return self.cli("edit", self.b, self.f, "--region", self.box, "--fill", "#ff0000",
                        "--protect", "2,2,3,3", "--receipt", self.first)

    def test_branch_replay_and_rollback(self):
        self.assertEqual(self.first_edit()["changed_pixels_inside"], 8)
        old = sha256(self.f)
        second, log = self.root / "v3.png", self.root / "r2.json"
        self.cli("edit", self.f, second, "--region", "3,3,6,6", "--fill", "#00ff00",
                 "--history", self.first, "--receipt", log)
        with Image.open(second) as im:
            self.assertEqual(im.getpixel((3, 3)), (255, 0, 0, 128))
            self.assertEqual(im.getpixel((2, 2)), (0, 0, 0, 255))
        tip, final = self.root / "v4.png", self.root / "r3.json"
        self.cli("edit", second, tip, "--region", "5,5,9,8", "--fill", "#445566",
                 "--receipt", final, "--history", log, "--history-sha256", sha256(log))
        r = self.cli("compare", self.b, tip, "--history", final, "--from-root")
        self.assertEqual((r["rounds"], r["changed_pixels_inside"]), (3, 27))
        saved = sha256(tip)
        branch = self.root / "fork.png"
        op = ("--region", "7,1,9,3", "--fill", "#ff44aa", "--history", self.first,
              "--receipt", self.root / "fork.json")
        self.cli("edit", second, branch, *op, fail=True)
        self.assertFalse(branch.exists())
        self.cli("edit", self.f, branch, *op)
        with Image.open(branch) as im:
            self.assertEqual(im.getpixel((4, 4)), self.im.getpixel((4, 4)))
        self.assertEqual((sha256(tip), sha256(self.f)), (saved, old))
        self.cli("compare", self.b, tip, "--history", final, "--from-root",
                 "--history-sha256", "0"*64, fail=True)
        self.im.save(second)
        self.cli("compare", self.b, tip, "--history", final, "--from-root", fail=True)

    def test_protected_hole_and_mask_tamper(self):
        allow, deny = self.root / "allow.png", self.root / "deny.png"
        m = Image.new("L", self.im.size)
        for p in [(1, 1), (2, 2), (3, 3)]:
            m.putpixel(p, 255)
        m.save(allow)
        m = Image.new("L", self.im.size)
        m.putpixel((2, 2), 255)
        m.save(deny)
        r = self.cli("edit", self.b, self.f, "--region", self.box, "--allow-mask", allow,
                     "--lock-mask", deny, "--fill", "#003344", "--receipt", self.first)
        self.assertEqual(r["changed_pixels_inside"], 2)
        with Image.open(self.f) as im:
            self.assertEqual(im.getpixel((2, 2)), self.im.getpixel((2, 2)))
        m.putpixel((1, 1), 127)
        m.save(deny)
        self.cli("compare", self.b, self.f, "--history", self.first, fail=True)
        self.cli("compare", self.b, self.f, "--mask", self.box, "--allow-mask", deny, fail=True)

    def test_alpha_drift_and_hidden_rgb(self):
        self.first_edit()
        for p, value in [((9, 7), (10, 20, 30, 127)), ((0, 0), (0, 2, 3, 0))]:
            with Image.open(self.f) as im:
                changed = im.copy()
            changed.putpixel(p, value)
            path = self.root / "drift.png"
            changed.save(path)
            r = self.cli("compare", self.b, path, "--mask", self.box, "--out", self.root / "bad.png", fail=True)
            self.assertEqual(r["changed_pixels_outside"], 1)
            self.assertFalse((self.root / "bad.png").exists())

    def test_noop_invalid_bounds_and_no_clobber(self):
        original = sha256(self.b)
        for box, color in [("0,0,1,1", "#aaaaaa"), ("1,1,2,2", "#0a141e"),
                           ("1,1,2.5,3", "#123456"), ("0,0,11,1", "#123456")]:
            self.cli("edit", self.b, self.f, "--region", box, "--fill", color, fail=True)
            self.assertFalse(self.f.exists())
        self.cli("compare", self.b, self.b, "--mask", self.box, fail=True)
        self.cli("edit", self.b, self.b, "--region", self.box, "--fill", "#ffffff", fail=True)
        self.first_edit()
        self.cli("compare", self.b, self.f, "--mask", "0,0,99,99", fail=True)
        self.cli("compare", self.b, self.f, "--mask", self.box, "--out", self.b, fail=True)
        self.assertEqual(sha256(self.b), original)

    def test_patch_and_png_text(self):
        meta = PngImagePlugin.PngInfo()
        meta.add_text("Notes", "μm 中文")
        self.im.save(self.b, pnginfo=meta, dpi=(300, 300))
        patch = self.root / "patch.png"
        im = Image.new("RGBA", (2, 2), (255, 0, 0, 0))
        im.putpixel((0, 0), (20, 100, 200, 255))
        im.save(patch)
        self.cli("edit", self.b, self.f, "--region", self.box, "--source", patch, fail=True)
        r = self.cli("edit", self.b, self.f, "--region", "1,1,3,3", "--source", patch,
                     "--receipt", self.first)
        self.assertEqual(r["changed_pixels_inside"], 1)
        with Image.open(self.f) as im:
            self.assertEqual(im.text["Notes"], "μm 中文")
            self.assertEqual(im.getpixel((2, 2)), self.im.getpixel((2, 2)))
        self.im.save(patch)
        self.cli("compare", self.b, self.f, "--history", self.first, fail=True)

    def test_explicit_task_and_version_failures(self):
        task, versions = self.root / "task.md", self.root / "versions.json"
        self.im.save(self.root / "v2.png")
        task.write_text("保留 v1 的标注，以 v2 为底图。", encoding="utf8")
        obj = dict(current="v1", specified="v1", versions={"v1": "v1.png",
                   "v2": dict(file="/input/v2.png", parent="v1", sha256=sha256(self.b))})
        write(versions, obj)
        cmd = ("versions", versions, "--task", task, "--input-root", self.root)
        self.assertEqual(self.cli(*cmd)["recommended_base"], "v2")
        task.write_text("基于第 2 版", encoding="utf8")
        self.assertEqual(self.cli(*cmd)["lineage"], ["v1", "v2"])
        for text in ("以 v7 为底图", "基于 v2，基于 v1", "不要以 v1 为底图", "Do not use v1 as the base"):
            task.write_text(text, encoding="utf8")
            self.cli(*cmd, fail=True)
        task.write_text("use version 2", encoding="utf8")
        self.assertEqual(self.cli(*cmd)["recommended_base"], "v2")
        for update in (dict(parent="v2"), dict(parent="unknown"), dict(sha256="0"*64),
                       dict(file="missing/v2.png"), dict(file="../v2.png")):
            write(versions, dict(obj, versions={"v1":"v1.png", "v2":dict(obj["versions"]["v2"], **update)}))
            self.cli(*cmd, fail=True)

    def test_input_digest_and_path_resolution(self):
        write(self.case, dict(case_id="G03", output_contract=self.oc,
                              input_files=["v1.png", "/input/v1.png"]))
        self.cli("inspect", self.case, "--input-root", self.root, fail=True)
        for spec in [dict(path="/input/v1.png", sha256="0"*64), dict(path="v1.png", bytes=1),
                     dict(path="sub/v1.png")]:
            write(self.case, dict(case_id="G03", output_contract=self.oc, input_files=[spec]))
            self.cli("inspect", self.case, "--input-root", self.root, fail=True)

    def test_delivery_integrity(self):
        self.first_edit()
        cmp = self.root / "before_after.png"
        args = ("--base", self.b, "--history", self.first)
        self.cli("compare", self.b, self.f, "--history", self.first, "--out", cmp)
        md = self.root / "changes.md"
        md.write_text(" ", encoding="utf8")
        self.cli("result", self.case, self.root, *args, fail=True)
        res = self.root / "result.json"
        self.assertFalse(res.exists())
        md.write_text("v1 red target, 8 changed, 0 outside", encoding="utf8")
        self.cli("result", self.case, self.root, *args)
        good = dict(case_id="G03", **self.oc)
        self.assertEqual(json.loads(res.read_text()), good)
        check = ("check", self.root, self.case, *args)
        self.cli(*check)
        for bad in [dict(good, figure="wrong.png"), dict(case_id="G03", note=str(good)),
                    dict(good, case_id="different")]:
            write(res, bad)
            self.cli(*check, fail=True)
        res.write_text('{"case_id":"bad",' + json.dumps(good)[1:])
        self.cli(*check, fail=True)
        write(res, good)
        for invalid in ("../v1.png", "/absolute.png", "figure.png"):
            write(self.case, dict(case_id="G03", output_contract=dict(self.oc, comparison=invalid)))
            self.cli(*check, fail=True)
        write(self.case, dict(case_id="G03", output_contract=self.oc))
        self.im.save(cmp)
        self.cli(*check, fail=True)
        cmp.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.cli(*check, fail=True)

    def test_svg_exact_text_and_history(self):
        data = ('<svg xmlns="http://www.w3.org/2000/svg"><text id="t">中文 μm #abcdef</text>'
                '<rect id="a" fill="#abcdef"/><circle id="b" fill="#abcdef"/></svg>').encode()
        a, b, c = [self.root / name for name in ("a.svg", "b.svg", "c.svg")]
        a.write_bytes(data)
        self.cli(a, b, "--id", "a", "--fill", "#ff0000", svg=True)
        self.cli(b, c, "--id", "b", "--fill", "#00ff00", svg=True)
        self.cli(b, c, "--id", "b", "--fill", "#00ff00", "--verify", svg=True)
        self.assertEqual(c.read_bytes(), data.replace(b'fill="#abcdef"', b'fill="#ff0000"', 1)
                         .replace(b'fill="#abcdef"', b'fill="#00ff00"'))
        c.write_bytes(c.read_bytes().replace(b"ff0000", b"000000"))
        self.cli(b, c, "--id", "b", "--fill", "#00ff00", "--verify", svg=True, fail=True)
        for bad in (data.replace(b'id="a"', b'id="b"'), data.replace(b"</svg>", b"<use/></svg>")):
            with self.assertRaises(ValueError):
                g03_svg.recolor(bad, "b", "#aaaaaa")


if __name__ == "__main__":
    unittest.main(verbosity=2)
