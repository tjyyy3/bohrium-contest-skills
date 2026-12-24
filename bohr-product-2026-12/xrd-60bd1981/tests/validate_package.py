"""Check the unpacked submission without writing anything to it."""
import ast
import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
files = []
total = 0
for item in root.rglob("*"):
    assert not item.is_symlink(), item
    assert item.name != "__pycache__", item
    if item.is_dir():
        continue
    assert item.suffix in {".md", ".py"}, item
    raw = item.read_bytes()
    text = raw.decode("utf-8")
    assert all(ch in "\t\r\n" or ord(ch) >= 32 for ch in text), item
    assert not re.search(r"(?i)(?:password|api[_-]?key|access[_-]?token|secret)\s*[:=]\s*\S+"
                         r"|-----BEGIN [A-Z ]*PRIVATE KEY|(?:ghp_|sk-)[A-Za-z0-9_-]{24,}", text), item
    if item.suffix == ".py":
        ast.parse(text, str(item))
    files.append(item.relative_to(root).as_posix())
    total += len(raw)
assert len(files) <= 48 and total < 1_800_000
assert {"fix_figure.py", "SKILL.md", "SUBMISSION.md", "xrdskill/svg.py",
        "xrdskill/layout.py", "xrdskill/__init__.py"} <= set(files)
skill = (root / "SKILL.md").read_text(encoding="utf-8")
assert re.match(r"^---\nname: [a-z0-9-]+\ndescription: [^:\n]+\n---\n", skill)
doc = (root / "SUBMISSION.md").read_text(encoding="utf-8")
assert re.findall(r"^#+ (.+)$", doc, re.M) == ["好任务", "好作品", "好效果"]
print("PASS", len(files), "UTF-8 files,", total, "bytes")
print("\n".join(sorted(files)))
