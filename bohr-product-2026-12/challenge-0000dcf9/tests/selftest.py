#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-test for g03_tools.py using synthetic images/versions."""
import json
import os
import shutil
import contextlib
import io
from types import SimpleNamespace
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


sys.path.insert(0, os.path.join(ROOT, "scripts"))
import g03_tools


def run(*argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = g03_tools.main(list(argv))
    return SimpleNamespace(returncode=code, stdout=stdout.getvalue(), stderr=stderr.getvalue())


def main():
    from PIL import Image
    tmp = tempfile.mkdtemp(prefix="g03_selftest_")
    try:
        inp = os.path.join(tmp, "input")
        out = os.path.join(tmp, "output")
        os.makedirs(inp)
        os.makedirs(out)
        # v1 base: white with a black target block at (50,30)-(110,90)
        v1 = Image.new("RGB", (200, 120), (255, 255, 255))
        for x in range(50, 110):
            for y in range(30, 90):
                v1.putpixel((x, y), (0, 0, 0))
        v1.save(os.path.join(inp, "v1.png"))
        # v2 current: v1 plus a confirmed change in a different area
        v2 = v1.copy()
        for x in range(10, 30):
            for y in range(10, 30):
                v2.putpixel((x, y), (0, 0, 255))
        v2.save(os.path.join(inp, "v2.png"))
        # reference with target block in red
        ref = Image.new("RGB", (200, 120), (255, 255, 255))
        for x in range(50, 110):
            for y in range(30, 90):
                ref.putpixel((x, y), (255, 0, 0))
        ref.save(os.path.join(inp, "reference.png"))
        with open(os.path.join(inp, "versions.json"), "w", encoding="utf-8") as fh:
            json.dump({"current": "v2", "specified": "v1", "versions": [
                {"id": "v1", "label": "第1版", "file": "/input/v1.png", "round": 1, "confirmed": True,
                 "modifications": ["初始化图例"]},
                {"id": "v2", "label": "第2版", "file": "/input/v2.png", "round": 2, "confirmed": True,
                 "modifications": ["左上角加标记"]}]}, fh, ensure_ascii=False, indent=2)
        with open(os.path.join(inp, "task.md"), "w", encoding="utf-8") as fh:
            fh.write("# 任务\n以 v1 为底图，仅把图例目标块替换为参考图的红色；其余区域保护。\n")
        case = {"case_id": "G03-TEST", "title": "synthetic",
                "output_contract": {"figure": {"type": "path", "required": True, "value": "figure.png"},
                                    "comparison": {"type": "path", "required": True, "value": "before_after.png"},
                                    "changes": {"type": "path", "required": True, "value": "changes.md"}},
                "output_root": "/app/output",
                "input_files": [{"path": "/input/v1.png"}, {"path": "/input/v2.png"},
                                {"path": "/input/reference.png"}, {"path": "/input/versions.json"},
                                {"path": "/input/task.md"}]}
        case_path = os.path.join(tmp, "case.json")
        with open(case_path, "w", encoding="utf-8") as fh:
            json.dump(case, fh, ensure_ascii=False, indent=2)

        # 1. inspect case
        p = run("inspect", case_path, "--input-root", inp, "--out", os.path.join(tmp, "work"))
        assert p.returncode == 0, p.stderr
        rep = json.loads(p.stdout)
        assert rep["output_contract"] == {"figure": "figure.png", "comparison": "before_after.png",
                                          "changes": "changes.md"}, rep["output_contract"]
        assert rep["input_files"]["v1.png"]["found"] is True
        assert rep["input_files"]["v1.png"]["width"] == 200
        assert rep["versions"]["current"] == "v2" and rep["versions"]["specified"] == "v1"

        # 2. versions -> v1 by spec/task, even though current is v2
        p = run("versions", os.path.join(inp, "versions.json"), "--input-root", inp,
                "--task", os.path.join(inp, "task.md"))
        assert p.returncode == 0, p.stderr
        vrep = json.loads(p.stdout)
        assert vrep["recommended_base"] == "v1", vrep
        assert vrep["current"] == "v2" and vrep["specified"] == "v1"
        assert "v1" in vrep["task_version_mentions"]
        assert any("specified base" in w for w in vrep["warnings"])
        assert vrep["base_entry"]["exists"] is True

        # 3. edit only bbox, from reference
        fig = os.path.join(out, "figure.png")
        p = run("edit", os.path.join(inp, "v1.png"), fig, "--region", "50,30,110,90",
                "--source", os.path.join(inp, "reference.png"), "--source-region", "50,30,110,90")
        assert p.returncode == 0, p.stdout + p.stderr
        erep = json.loads(p.stdout)
        assert erep["protected_ok"] is True
        assert erep["changed_pixels_outside"] == 0
        assert erep["changed_pixels_inside"] == 60 * 60
        # verify pixel outside and inside
        a = Image.open(os.path.join(inp, "v1.png")).convert("RGB")
        b = Image.open(fig).convert("RGB")
        assert a.getpixel((0, 0)) == b.getpixel((0, 0)) == (255, 255, 255)
        assert b.getpixel((55, 35)) == (255, 0, 0)
        assert a.getpixel((55, 35)) == (0, 0, 0)

        # 4. compare with mask -> protected ok, before_after written
        cmp_path = os.path.join(out, "before_after.png")
        p = run("compare", os.path.join(inp, "v1.png"), fig, "--mask", "50,30,110,90", "--out", cmp_path)
        assert p.returncode == 0, p.stdout + p.stderr
        crep = json.loads(p.stdout)
        assert crep["protected_ok"] is True
        assert crep["changed_pixels"] == 3600
        assert crep["changed_bbox"] == [50, 30, 110, 90], crep["changed_bbox"]
        assert os.path.isfile(cmp_path) and os.path.getsize(cmp_path) > 0

        # 5. simulate out-of-mask change (e.g. model drift) -> must fail
        drift = os.path.join(tmp, "drift.png")
        d = b.copy()
        d.putpixel((5, 5), (1, 2, 3))
        d.save(drift)
        p = run("compare", os.path.join(inp, "v1.png"), drift, "--mask", "50,30,110,90")
        assert p.returncode == 1, p.stdout
        drep = json.loads(p.stdout)
        assert drep["protected_ok"] is False
        assert drep["changed_pixels_outside_protected"] == 1

        # 6. check: missing -> fail; complete -> pass
        p = run("check", out, case_path, "--base", os.path.join(inp, "v1.png"), "--mask", "50,30,110,90")
        assert p.returncode == 1
        with open(os.path.join(out, "changes.md"), "w", encoding="utf-8") as fh:
            fh.write("# changes\n- base v1\n")
        p = run("result", case_path, out, "--base", os.path.join(inp, "v1.png"), "--mask", "50,30,110,90")
        assert p.returncode == 0, p.stdout + p.stderr
        p = run("check", out, case_path, "--base", os.path.join(inp, "v1.png"), "--mask", "50,30,110,90")
        assert p.returncode == 0, p.stdout + p.stderr
        assert json.loads(p.stdout)["ok"] is True

        # 7. wrong size figure fails base size check
        Image.new("RGB", (100, 60), (0, 0, 0)).save(fig)
        p = run("check", out, case_path, "--base", os.path.join(inp, "v1.png"), "--mask", "50,30,110,90")
        assert p.returncode == 1
        assert any("size" in x for x in json.loads(p.stdout)["problems"])

        print("PASS: g03 selftest 7 groups (inspect, versions, edit, compare ok, drift fail, check, size)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
    import unittest
    import test_regression
    unittest.main(module=test_regression, verbosity=2)
