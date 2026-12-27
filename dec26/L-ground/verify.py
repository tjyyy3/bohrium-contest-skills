"""Reproducible checks on invented material only. No external data or services."""
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
import sys
import unicodedata

import demo
from audit import audit, bind, claim
from library import load, require, save, snapshot
from operations import build, recover, replay
from quantities import compatible, quantities
from search import query, rules


# Relevant unique documents by fixture ordinal, fixed from the written materials.
PROBES = [
    ("2 h", "123"), ("240 μg/mL", "2"), ("0.28 mg/mL", "3"),
    ("≤250 mg/L", "1"), ("30 min", "2"), ("90 min", "4"),
    ("暗室", "1234"), ("Amber strip", "1234"), ("Kite", "23"),
    ("0.28 g/mL", ""), ("fluorescence", ""), ("2 min", ""),
]


def folded(text):
    return unicodedata.normalize("NFKC", text).casefold()


def compare(folder):
    idx = load(folder/"index.json")
    docs = {f["doc"]: (folder/"materials"/f["path"]).read_text(encoding="utf8")
            for f in idx["files"][:5]}
    terms = idx["plan"]["terms"]
    rows = []
    for term, labels in PROBES:
        expected = ["D"+n for n in labels]
        expansion = next((g for g in terms if term in g), [term])

        def literal(words):
            return [key for key, body in docs.items() if
                    any(folded(word) in folded(line) for word in words for line in body.splitlines())]

        result = query(idx, {"all": [term]}, rules(terms))
        matched = sorted({hit["ref"].split(".")[0] for hit in result["ranked"]})
        rows.append(dict(term=term, terms=expansion, expected=expected, literal=literal([term]),
                         expanded=literal(expansion), structured=matched))
    totals = {"terms": len(rows), "unique_documents": len(docs),
              "relevant_pairs": sum(len(row["expected"]) for row in rows)}
    for k in ("literal", "expanded", "structured"):
        counts = {"tp": 0, "fp": 0, "fn": 0}
        for row in rows:
            truth, found = set(row["expected"]), set(row[k])
            counts["tp"] += len(truth & found)
            counts["fp"] += len(found - truth)
            counts["fn"] += len(truth - found)
        totals[k] = counts
    save(folder.parent/"comparison.json", dict(pairs=rows, totals=totals))
    print("Retrieval:", totals)
    require(all(r["structured"] == r["expected"] for r in rows), "check comparison.json")


def rejection(label, action, rejected):
    try:
        action()
    except ValueError as exc:
        rejected[label] = str(exc)
        return
    raise AssertionError("accepted erroneous input: "+label)


def checks(folder, rejected):
    idx = load(folder/"index.json")
    replies = load(folder/"answers.json")
    checked = audit(idx, replies)
    result = load(folder/"example-result.json")
    case = load(folder/"example-case.json")
    bind(checked, case, result)
    require(len(idx["queries"]["reading"]["variants"]["mass/volume"]) == 2, "compare both readings")
    require(len(idx["duplicates"]) == 1 and idx["files"][6]["status"] == "missing"
            and "sha256" not in idx["files"][7] and idx["files"][7]["status"] == "restricted", "file accounting")
    require(idx["queries"]["same_conditions"]["matched"] == 3, "cross-format retrieval")
    require(idx["queries"]["spectrum"]["matched"] == 0, "negative search")
    require(idx["links"][0]["verification"] == "located" and idx["links"][0]["locations"][0]["at"] == "L1-L2",
            "administrative version source")
    row = replies["reading"]["claims"][0]
    for label, replacement in [
        ("wrong time", {"say": row["say"].replace("2 h", "2 s")}),
        ("wrong concentration", {"say": row["say"].replace("240", "280")}),
        ("missing unit", {"say": row["say"].replace(" mg/L", "")}),
        ("different group", {"refs": ["D2.3"]}),
        ("invented reference", {"refs": ["D8.1"]}),
        ("wrong condition", {"when": ["明室"]}),
        ("wrong translation", {"when": [{"as": "暗室", "quote": "Kite"}]}),
        ("wrong cell", {"refs": [{"ref": "D2.2", "take": [1, 2, 3, 4]}]}),
        ("invented quote", {"refs": [{"ref": "D2.2", "quote": "cold"}]}),
        ("cut numeric", {"refs": [{"ref": "D2.2", "quote": "40", "take": [5]}]}),
        ("unscoped condition", {"when": None}),
        ("two sentences", {"say": row["say"]+"重复。"}),
    ]:
        rejection(label, lambda: claim(idx, dict(row, **replacement)), rejected)
    rejection("mixing two rows", lambda: claim(idx, dict(say="Kite light 组为 240 mg/L。",
              refs=["D2.2", "D2.3"], when=["Kite", "light"])), rejected)
    rejection("dropped bound", lambda: claim(idx, dict(say="上限为 250 mg/L。", when=[], refs=["D1.2"])), rejected)
    rejection("cut bound", lambda: claim(idx, dict(say="浓度 250 mg/L。", when=[],
              refs=[{"ref":"D1.2","quote":"0.25 mg/mL"}])), rejected)
    rejection("missing question", lambda: audit(idx, {"duration": replies["duration"]}), rejected)
    altered = deepcopy(replies)
    altered["spectrum"].pop("next")
    rejection("no recovery", lambda: audit(idx, altered), rejected)
    altered = deepcopy(replies)
    altered["reading"]["claims"] = [row, dict(row, refs=["D6.2"])]
    rejection("duplicate conflict", lambda: audit(idx, altered), rejected)
    altered = deepcopy(replies)
    altered["same_conditions"] = [replies["duration"]["claims"][1]]
    rejection("outside version scope", lambda: audit(idx, altered), rejected)
    edited = deepcopy(result)
    edited["items"]["reading"]["claims"][0]["citations"][0]["path"] = "wrong.csv"
    rejection("modified final citation", lambda: bind(checked, case, edited), rejected)
    rejection("case id drift", lambda: bind(checked, case, dict(result, case_id="other")), rejected)
    incomplete = dict(result)
    incomplete.pop("changes")
    rejection("required field absent", lambda: bind(checked, case, incomplete), rejected)
    plus = {"op": "difference", "args": [["D3.2", "280 mg/L"], ["D2.2", "240 mg/L"]], "result": "40 mg/L"}
    derived = dict(say="Kite 两处读数相差 40 mg/L。", refs=["D2.2", "D3.2"], when=["Kite"], calc=plus)
    claim(idx, derived)
    derived.update(say="Kite 两处读数相差 50 mg/L。", calc=dict(plus, result="50 mg/L"))
    rejection("wrong arithmetic", lambda: claim(idx, derived), rejected)
    altered = deepcopy(idx)
    altered["blocks"]["D1.2"]["parts"][0]["text"] = "fabricated"
    path = folder/"tampered.json"
    save(path, altered)
    rejection("modified index", lambda: replay(folder/"materials", path), rejected)
    tasks = [{"id": name, "key": name, "sha256": "0"*64, "to": str(i)+".txt"}
             for i, name in enumerate(["ledger", "book", "archive", "run/restricted.txt"])]
    events = recover(folder/"materials", idx, tasks, folder/"blocked-copy", folder/"blocked.json")["events"]
    require(all(e["status"] == "skipped" for e in events) and not list((folder/"blocked-copy").iterdir()),
            "recovery should skip ambiguous, mismatched and unauthorized requests")
    print("Recovery:", [e["issue"] for e in events])
    replay(folder/"materials", folder/"index.json")


def unfamiliar(folder, rejected):
    root = folder/"odd"
    root.mkdir()
    (root/"micro.data").write_text(
        '{"筐/架~":[{"菌名代号":"Vela","◆":[{"针":120,"钟":"min","级":"低照度","比例":1.20e-4}]}]}',
        encoding="utf8")
    (root/"messy.jsonl").write_text(
        '{"A":1}\n{"a":}\n{"A":3}\n{"dup":0,"dup":1}', encoding="utf8")
    (root/"nested.tsv").write_bytes('sample\trelease (μg/mL)\n"Run\nGreen"\t250'.encode("utf-16"))
    (root/"matrix.md").write_text("# 重复观察\n\n| 类别 | 时长 (s) |\n| --- | ---: |\n| Vela | 7200 |", encoding="utf8")
    (root/"xml.html").write_text(
        "<article><script>hidden</script><table><tr><th>id</th><th>duration</th></tr>"
        "<tr><td>Vela</td><td>two hours</td></tr></table></article>", encoding="utf8")
    (root/"empty.txt").write_bytes(b"")
    (root/"bad.csv").write_bytes(b'a,b\n"unterminated,3')
    (root/"wrong.txt").write_bytes(b"\xff\xfe\xfa")
    (root/"extra.xyz").write_bytes(b"\x00\x00")
    (root/"hold.txt").write_text("restricted field", encoding="utf8")
    (root/"pre.txt").write_bytes(b"version drift")
    (root/"nothing").mkdir()
    plan = {
        "files": [{"path": "micro.data", "format": "json"}, "messy.jsonl",
                  {"path": "nested.tsv", "encoding": "utf-16"}, "matrix.md", "xml.html",
                  "empty.txt", "bad.csv", "wrong.txt", "extra.xyz", {"path": "hold.txt", "access": "list"},
                  {"path": "pre.txt", "sha256": "1"*64}],
        "queries": {"mix": {"all": ["Vela", "2 h"]}, "blank": "restricted field"},
        "folders": ["nothing"],
    }
    idx = build(root, plan)
    hits = idx["queries"]["mix"]["ranked"]
    native = {idx["blocks"][m["ref"]]["parts"][0]["at"] for m in hits}
    require(native == {"/筐~1架~0/0/◆/0/针", "L5/A", "L1/node2/A"} and len(hits) == 3,
            f"unfamiliar structure matches: {native}")
    require(not idx["queries"]["blank"]["ranked"] and "sha256" not in idx["files"][9],
            "do not index restricted text")
    require(len(idx["files"][1]["issues"]) == 2 and idx["files"][1]["units"] == 2,
            "line-level isolation")
    require(idx["blocks"]["D1.2"]["parts"][3]["text"] == "1.20e-4", "JSON lexical fidelity")
    require(idx["blocks"]["D3.2"]["parts"][1]["at"] == "L2-L3/B", "multiline coordinate")
    require(idx["folders"][0]["status"] == "empty" and not snapshot(root, {"files": []})["blocks"],
            "empty folder or manifest")
    statuses = [f["status"] for f in idx["files"]]
    require(statuses == ["ok", "partial", "ok", "ok", "ok", "empty", "partial", "decode_error",
                         "unsupported", "restricted", "mismatch"], f"unexpected file statuses {statuses}")
    record = {"say": "Vela 低照度两小时。", "when": ["Vela", "低照度"], "refs": [{"ref":"D1.2","pair":[1,2]}]}
    checked = claim(idx, record)
    require(checked["numbers"][0]["at"] == "/筐~1架~0/0/◆/0/针", "JSON Pointer escaping")
    claim(idx, {"say": "该次读数为 0.25 mg/mL。", "refs": ["D3.2"], "when": []})
    for label, ref in [("no unit binding", "D1.2"), ("inverted pair", {"ref":"D1.2","pair":[2,1]}),
                       ("omitted unit cell", {"ref":"D1.2","pair":[1,2],"take":[1,3]})]:
        rejection(label, lambda: claim(idx, dict(record, refs=[ref])), rejected)
    for label, invalid in [
        ("parent path", {"files": ["../file"]}), ("absolute path", {"files": ["/outside"]}),
        ("duplicate path", {"files": ["matrix.md", "matrix.md"]}),
        ("unknown policy", {"files": [{"path":"hold.txt", "access":"maybe"}]}),
        ("typo filter", {"files": [], "queries": {"x": {"wher": {}}}}),
        ("unbounded term", {"files": [], "queries": {"x": " "}}),
        ("invalid id", {"files": [], "queries": {"": "query"}}),
        ("out-of-scope path", {"files": [], "queries": {"x":{"paths":["alien"]}}}),
        ("suspicious metadata", {"files": [{"path":"matrix.md","meta":"invalid"}]}),
    ]:
        rejection(label, lambda: build(root, invalid), rejected)
    (root/"empty-edge.md").write_text("| label | span (min) | note |\n|---|---|---|\n||20±2|text|\n|K|5–7||", encoding="utf8")
    (root/"comma.tsv").write_text("tag\tvalue\nK\t0,5 g/L\n",encoding="utf8")
    (root/"span.html").write_text("<table><tr><th>A</th><th>size (m)</th></tr>"
       '<tr><td rowspan="2">B</td><td>1</td></tr><tr><td>5</td></tr></table>', encoding="utf8")
    edge = build(root, {"files":["empty-edge.md","comma.tsv","span.html"]})
    require(edge["files"][0]["status"] == "ok" and edge["blocks"]["D1.2"]["parts"][1]["text"] == "20±2",
            "preserve edge cells")
    require(edge["files"][2]["status"] == "partial" and not edge["blocks"]["D3.3"]["parts"][0].get("key"),
            "merged table needs manual alignment")
    claim(edge, {"say":"时长为 20±2 min。","refs":["D1.2"],"when":[]})
    claim(edge, {"say":"K 为 5–7 min。","refs":["D1.3"],"when":["K"]})
    rejection("range as point", lambda: claim(edge, {"say":"K 为 7 min。","refs":["D1.3"],"when":["K"]}), rejected)
    rejection("split decimal", lambda: claim(edge, {"say":"K 为 5 g/L。","refs":["D2.2"],"when":["K"]}), rejected)
    comma = build(root, {"files":[{"path":"comma.tsv","decimal":","}]})
    claim(comma, {"say":"K 为 500 mg/L。","refs":["D1.2"],"when":["K"]})
    (root/"mixed.txt").write_text("Under argon, yield was 87%.\nUnder air, yield was 75%.", encoding="utf8")
    (root/"twin.csv").write_text("Batch,Actual (mg/L),Target (mg/L)\nKite,20,15\n", encoding="utf8")
    (root/"parent.json").write_text('{"window":"2 h","observations":[{"vial":"S7","c":"25 mg/L"}]}',encoding="utf8")
    cross = build(root, {"files":["mixed.txt","twin.csv","parent.json"]})
    wrong = {"say":"Under air, yield was 87%.","refs":["D1.1"],"when":["Under air"]}
    rejection("cross-sentence measurement", lambda: claim(cross, wrong), rejected)
    narrowed = [{"ref":"D1.1","quote":"Under air, yield was 75%."}]
    claim(cross, dict(wrong, say="Under air, yield was 75%.", refs=narrowed))
    mismatch = {"say":"Kite Actual 15 mg/L。","refs":["D2.2"],"when":["Kite","Actual"]}
    rejection("wrong header", lambda: claim(cross, mismatch), rejected)
    rejection("ambiguous columns", lambda: claim(cross, dict(mismatch, when=["Kite"])), rejected)
    claim(cross, dict(mismatch, say="Kite Actual 20 mg/L。"))
    claim(cross, {"say":"S7 at 2 h was 25 mg/L.","refs":["D3.2"],"when":["2 h"]})
    rejection("changed sample id", lambda: claim(cross, {"say":"S8 at 2 h was 25 mg/L.",
              "refs":["D3.2"],"when":["2 h"]}), rejected)
    (root/"focus.json").write_text('{"directions":"irrelevant", "src/q":[{"~":{"e":"evidence"}}]}',encoding="utf8")
    focused = build(root, {"files":[{"path":"focus.json","pointer":"/src~1q/0/~0"}],
                           "queries":{"want":"evidence","skip":"irrelevant"}})
    require(focused["queries"]["want"]["matched"] == 1 and not focused["queries"]["skip"]["matched"]
            and focused["blocks"]["D1.1"]["parts"][0]["at"] == "/src~1q/0/~0/e", "JSON scope")
    path = folder/"odd-index.json"
    save(path, idx)
    replay(root, path)
    (root/"matrix.md").write_bytes(b"synthetic change for the replay test")
    rejection("changed source", lambda: replay(root, path), rejected)
    print("Unfamiliar formats:", statuses, "verified hits:", [m["ref"] for m in hits])


def unit_tests():
    pairs = [
        ("2 h", "一百二十分钟"), ("two hours", "7.2 × 10³ s"),
        ("1 mg/mL", "1 g/L"), ("250 μg/mL", "0.25 mg mL⁻¹"),
        ("37 °C", "310.15 K"), ("≥0.2 mM", "至少 200 μmol/L"),
        ("0.02 %", "百分之零点零二"), ("10 cm²", "1000 mm²"),
        ("24 mg/kg/day", "1 mg/kg/h"), ("3-day", "72 h"),
        ("30 mg mL^{-1}", "30 g/L"), ("10 μg⋅mL⁻¹", "10 mg/L"),
        ("30 mg mL-1", "30 g/L"), ("10⁻⁵ mol/L", "10 μM"), ("每毫升五微克", "5 mg/L"),
        ("-0.5 μg", "− 500 ng"), ("约 1 mL", "about 1000 μL"),
    ]
    different = [
        ("不到2小时", "2 h"), ("不超过30分钟", "30 min"),
        ("≤2 h", "2 h"), (">5 mg/L", "≥5 mg/L"), ("2 mM", "2 mm"),
        ("40 mg/kg/day", "40 mg/kg/h"), ("7 min", "7 ms"), ("1%", "1"),
        ("2 ℃", "2 K"), ("约 2 h", "2 h"), ("2 h", "− 2 h"), ("3 cm²", "3 cm"),
        ("250 μg/L", "250 μg/mL"), ("7 g", "7 mg"), ("2 %", "2 pp")
    ]
    for expected, examples in ((True, pairs), (False, different)):
        for a, b in examples:
            left, right = quantities(a), quantities(b)
            require(len(left) == len(right) == 1 and compatible(left[0], right[0]) == expected,
                    f"unexpected quantity relation: {a}, {b}: {left} {right}")
    print(f"Quantities: {len(pairs)} equal, {len(different)} distinct pairs")


def run(folder):
    folder.mkdir()
    demo_folder = folder/"example"
    with (folder/"example.txt").open("x", encoding="utf8") as output, redirect_stdout(output):
        demo.run(demo_folder)
    compare(demo_folder)
    rejected = {}
    checks(demo_folder, rejected)
    unfamiliar(folder, rejected)
    unit_tests()
    save(folder/"rejections.json", rejected)
    print(f"PASS | {len(rejected)} invalid changes rejected | review comparison.json and rejections.json")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -B verify.py NEW_DIRECTORY")
    if Path(sys.argv[1]).exists():
        raise SystemExit("Directory exists. Choose a fresh path for verification.")
    run(Path(sys.argv[1]))
