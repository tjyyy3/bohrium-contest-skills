"""Run all G02 offline tests."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

RELATIONS = {
    "nodes": [
        {"id": "A", "label": "底物 Substrate"},
        {"id": "B", "label": "中间体 Intermediate"},
        {"id": "C", "label": "产物 Product"},
        {"id": "D", "label": "抑制剂 Inhibitor"},
    ],
    "relations": [
        {"from": "A", "to": "B", "label": "催化"},
        {"from": "C", "to": "B", "label": "反向汇聚"},
        {"from": "B", "to": "C", "label": "生成", "direction": "双向"},
        {"from": "D", "to": "C", "label": "抑制", "direction": "抑制"},
        "A -- D (对照)",
    ],
}

if __name__ == "__main__":
    suite = unittest.defaultTestLoader.discover(str(HERE), pattern="test_*.py")
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
