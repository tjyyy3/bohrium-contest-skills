"""Create an entirely synthetic library and measure passage visibility locally."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import json
import re
import subprocess
import sys

import locate

OLD = "# 光谱台 B-7 旧操作稿 R1\n台位 B-7 的暗场时间为 80 ms。\n"
NEW = "# S-17 实施单 R2\n2025-05-01 起，限校准模式。\n暗场积分\n设为 12 ms。\n\n样品模式仍待核准。\n"
SOURCES = {
    "admin/changes.txt": "B-7 又名 S-17。R2 自 2025-05-01 替代 R1，仅限校准模式。\nR9 只调整目录，未修订参数。\n",
    "archive/r1.md": OLD,
    "inbox/copy.md": OLD,
    "docs/current.md": NEW,
    "notes/R9.md": "台位 B-7 的暗场时间为 80 ms（转录旧稿，勿作现行设置）。\n",
    "log/a.csv": "event,bench,mode,dark_ms\nE3,S-17,calibration,14\nE8,K,other,5\n",
    "log/b.tsv": "event\tbench\tmode\tdark_ms\nE1\tZ\tother\t6\nE3\tB-7\tcalibration\t16\nE8\tK\tother\t5\n",
    "pending/note.txt": "",
}
TERMS = ["B-7", "S-17", "暗场", "样品", "E3", "R9"]
# Manual landmarks in this fixture only. Require every listed line, including units.
LANDMARKS = [
    ("admin/changes.txt", (1, 2)), ("archive/r1.md", (1, 2)),
    ("notes/R9.md", (1,)), ("docs/current.md", (1, 2, 3, 4)),
    ("docs/current.md", (6,)), ("log/a.csv", (1, 2)), ("log/b.tsv", (1, 3)),
]


def measure(label, spans):
    visible = {(path, i) for path, left, right in spans for i in range(left, right+1)}
    missing = [path for path, rows in LANDMARKS if not all((path, i) in visible for i in rows)]
    print(f"{label:15} blocks={len(spans)} lines={len(visible)} visible={len(LANDMARKS)-len(missing)}/{len(LANDMARKS)} missing={missing}")


def invoke(root, names, radius, inventory=None, terms=TERMS):
    cmd = [sys.executable, "-B", "-X", "utf8", str(Path(locate.__file__)), str(root),
           *names, "-C", str(radius), "--limit", "0", "--full"]
    for term in terms:
        cmd.extend(["-q", term])
    if inventory:
        cmd.extend(["-i", str(inventory)])
    return subprocess.run(cmd, text=True, encoding="utf-8", capture_output=True, timeout=20)


def restore(work, rows, old, expected):
    root = work / "library"
    choices = [row["path"] for row in rows if row["sha256"] == expected and not row["issue"]]
    if len(choices) != 1 or (root / old).exists():
        raise ValueError("stop: ambiguous source, missing content or live original")
    data = (root / choices[0]).read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("stop: content changed")
    restored = work / "restored" / old
    restored.parent.mkdir(parents=True, exist_ok=True)
    with restored.open("xb") as output:
        output.write(data)
    if sha256(restored.read_bytes()).hexdigest() != expected:
        raise ValueError("restored copy failed verification")
    print("verified copy:", choices[0], "-> restored/" + old, expected)


def run(work):
    work.mkdir()
    root = work / "library"
    for name, content in SOURCES.items():
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content.encode())
    request = {
        "case_id": "lamp-demo", "as_of": "2025-06-01",
        "questions": {"A": "B-7 校准暗场该设多少？R9 里的 80 ms 还有效吗？",
                      "B": "样品模式能照用吗？", "C": "E3 实际记录能定为一个值吗？"},
        "allow": list(SOURCES) + ["old/R2.md"], "metadata_only": ["closed/raw.bin"],
        "catalog": {"old/R2.md": sha256(NEW.encode()).hexdigest()},
        "instruction": "合成演示。以签发实施单和管理说明判适用性。两份日志同权。仅在独立副本恢复索引旧路径，核验后保留缺口。",
        "output_contract": {"replies": "按题号回答、附原文定位与限度", "library": "清单与版本",
                            "actions": "实际操作和恢复核验", "gaps": "跳过和待办", "status": "总体状态"},
    }
    (work / "case.json").write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
    bare = []
    for name in request["allow"]:
        if not (root / name).is_file():
            continue
        lines = (root / name).read_text(encoding="utf-8").splitlines()
        bare.extend((name, a+1, b) for a, b in locate.blocks(lines, list(map(locate.fold, TERMS)), 0))
    measure("literal lines", bare)
    inventory = work / "inventory.tsv"
    for radius in (0, 1, 2):
        result = invoke(root, request["allow"], radius, inventory if radius == 2 else None)
        if result.returncode != 1 or "FileNotFoundError" not in result.stdout or "empty file" not in result.stdout:
            raise RuntimeError(result.stderr or "check the fixture and skipped files")
        (work / f"hits-{radius}.txt").write_text(result.stdout, encoding="utf-8")
        spans = [(name, int(a), int(b)) for name, a, b in re.findall(
            r"^(\S+):L(\d+)-L(\d+)$", result.stdout, re.M)]
        measure(f"same bytes C={radius}", spans)
    with inventory.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    old, expected = next(iter(request["catalog"].items()))
    restore(work, rows, old, expected)
    print("replay after restore")
    rebuilt = work / "restored.tsv"
    replay = invoke(work / "restored", [old], 2, rebuilt)
    if replay.returncode or f"{old}:L1-L6" not in replay.stdout:
        raise RuntimeError("restored passage not found")
    (work / "replay.txt").write_text(replay.stdout, encoding="utf-8")
    with rebuilt.open(encoding="utf-8", newline="") as stream:
        after = next(csv.DictReader(stream, delimiter="\t"))
    before = next(row for row in rows if row["path"] == old)
    if not before["issue"] or after["issue"] or after["sha256"] != expected or after["path"] != old:
        raise RuntimeError("recheck index rows")
    for terms, count in [(["B-7"], 0), (["B-7", "S-17"], 1)]:
        result = invoke(work / "restored", [old], 1, terms=terms)
        if result.returncode or f"{count}/{count} blocks" not in result.stdout:
            raise RuntimeError("check alias scope and restored source")
        print("alias trial:", " OR ".join(terms), "blocks", count)
    locate.check(root, "docs/current.md", expected, "L3-L4", "设为 12 ms。")
    for where, part in [("L2-L3", "12 ms"), ("L3-L4", "80 ms"), ("L3-L4", "2 ms")]:
        try:
            locate.check(root, "docs/current.md", expected, where, part)
        except ValueError as exc:
            print("rejected", where, part, str(exc))
        else:
            raise AssertionError("bad citation passed")
    print("partial: old link is still missing at source; empty note; metadata-only record not opened")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path, help="a fresh path for the example")
    directory = parser.parse_args().new_directory
    if directory.exists():
        parser.error("choose a new directory; existing files are left untouched")
    run(directory)
