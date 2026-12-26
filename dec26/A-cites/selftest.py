"""Run the original, synthetic, local examples. Never used to process user cases."""
from pathlib import Path
import json

from anchors import build, excerpt, pick, literal_json
from signals import (candidates, changed, compare_cues, keys, marks, passages,
                     ranked, revise, wording, markers)
from recheck import verify

BASE = Path(__file__).resolve().parent / "examples"


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def roundtrip(name):
    path = BASE / (name + ".json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    data = build([path])
    require(data["rows"] and build([path]) == data, "nondeterministic or empty " + name)
    for r in data["rows"]:
        value = raw
        for key in r["at"].split("/")[1:]:
            key = key.replace("~1", "/").replace("~0", "~")
            value = value[int(key)] if isinstance(value, list) else value[key]
        require(value[r["start"]:r["end"]] == r["text"], "bad slice " + r["at"])
    return data


def edits(a, b, c):
    loc, part = excerpt(a, 1, 0, 22)
    require(part.endswith("叶斑[1]") and loc.endswith("@0:22"), "atomic claim")
    source = pick(a, 10)
    require("更正" in source["info"] and "12/60" in source["text"], "version context")
    require("15/60" in pick(a, 6)["text"], "competing version missing")
    s, t = pick(a, 2)["text"], pick(a, 14)["text"]
    require("opposing direction cues" in compare_cues(s, t), "reversed direction")
    fix = revise(s, "面积增加了5个百分点", "面积占比由20%降至15%")
    require(fix == "病斑面积占比由20%降至15%[2]。" and not compare_cues(fix, t), "edit scope")
    for old in ("[1]", "never there", ""):
        try:
            revise(pick(a, 1)["text"], old, "x")
        except ValueError:
            continue
        raise AssertionError("ambiguous edit accepted")
    doc = pick(b, 2)
    links = candidates(b["rows"], doc)
    old, alt = links["a"][0][0], links["?"][0][0]
    require((old["id"], alt["id"]) == (6, 7), "off-key evidence")
    require(wording(doc["text"], old["text"]) == [["flow", "yield"]], "endpoint contrast")
    safe = revise(doc["text"], "[A]", "[B]")
    require(safe == "Flow increased by 8% [B]." and not compare_cues(safe, alt["text"], "b"), "retarget")
    unsafe = safe.replace("8%", "48%")
    require(compare_cues(unsafe, alt["text"])["unmatched numeric strings"] == ["48%"], "numeric drift")
    before = pick(b, 4)["text"]
    after = "The yield difference was not significant [B]."
    require({"limit", "force"} <= changed(before, after).keys(), "claim strength")
    require("撤稿" in pick(c, 6)["info"] and not candidates(c["rows"], pick(c, 4))["10"], "status / title")
    require(markers(pick(a, 1)["text"]) == [(19, 22, "[1]"), (38, 41, "[1]")], "repeated citation positions")
    require([m[2] for m in markers("Li (2021), 95% CI [1, 2] [7]")] == ["(2021)", "[7]"], "year navigation")
    require(keys("[2,4–6]，95% CI [1,2]") == ["2", "4", "5", "6"], "interval vs citation")
    require(marks("−1.7e−3 mg [3]")["num"] == ["−1.7e−3mg"], "negative exponent")
    require(not {"force", "neg"}.intersection(marks("使用无机材料。")), "technical noun")
    require("force" in marks("涂层使损失减少。") and "neg" in marks("insufficient evidence"),
            "polarity across languages")
    require("relation" in marks("a causal model") and "force" not in marks("a causal model"),
            "mention vs assertion")
    print("OK  version, direction, endpoint, polarity, ambiguous edit, numeric drift, missing text")


def validation(data):
    loc, original = excerpt(data, 2)
    at, evidence = excerpt(data, 6)
    pair = dict(quote=original, location=loc, source_quote=evidence, source_location=at)
    result = dict(case_id="river", issues=[pair], coverage=["flow only"], state="partial")
    errors, _, checked = verify(data, result)
    require(not errors and len(checked) == 2, "exact quote pairs")
    for key, value in (("quote", original.lower()), ("source_location", excerpt(data, 7)[0]),
                      ("location", loc.replace("L1", "L2"))):
        bad = dict(result, issues=[dict(pair, **{key: value})])
        require(verify(data, bad)[0], "missed " + key)
    drift = dict(pair, replacement="Yield increased by 8% [A].")
    _, manual, _ = verify(data, dict(result, issues=[drift]))
    require(any("flow" in x and "yield" in x for x in manual), "silently changed endpoint")
    require(verify(data, dict(result, case_id="other"))[0], "wrong case")
    require(verify(data, {k: v for k, v in result.items() if k != "coverage"})[0], "missing field")
    require(literal_json("[0.0500,1.20e-3,-0]") == ["0.0500", "1.20e-3", "-0"], "numeric spelling")
    try:
        literal_json('{"field":1,"field":2}')
    except ValueError:
        pass
    else:
        raise AssertionError("duplicate key")
    print("OK  exact quote/location pairs, five altered records, numeric spelling and duplicate keys")


def compare_lookup():
    # One manually selected passage per cited key. 0 = title only.
    targets = [2, 1, 2, 2, 2, 1, 2, 1, 2, 2, 2, 2, 0, 0]
    rows = roundtrip("lookup")["rows"]
    drafts = [r for r in rows if r["at"].startswith("/manuscript/")]
    require(len(drafts) == len(targets), "lookup fixture changed")
    for order, sequence in (("input", rows), ("reversed", rows[::-1])):
        # Reset tie-breaking IDs while preserving each original pointer.
        renumbered = [dict(row, id=i) for i, row in enumerate(sequence, 1)]
        pool = passages(renumbered)
        hit = [0, 0, 0, 0]
        misses = []
        empty = 0
        for q, target in zip(drafts, targets):
            query = next(r for r in renumbered if r["at"] == q["at"])
            key, = keys(query["text"])
            raw = [r["at"] for r, k, terms in pool if k == key]
            rank = [r["at"] for r, terms in ranked(pool, query)[key]]
            if not target:
                empty += int(not raw and not rank)
                continue
            ptr = f"/sources/{key}/body/{target-1}"
            require(ptr in raw, "target absent " + ptr)
            for i, options in enumerate((raw[:1], rank[:1], raw[:3], rank[:3])):
                hit[i] += int(ptr in options)
            if ptr not in rank[:1]:
                misses.append(key)
        print(order, "| first raw / ranked", hit[:2], "of 12 | top 3", hit[2:],
              "| title-only empty", empty, "of 2 | ranked misses", ",".join(misses))
        require(empty == 2 and hit[3] == 12, "missing passage or false title")
    print("Synthetic passage retrieval only. No automatic truth or support verdict.")


if __name__ == "__main__":
    docs = [roundtrip(name) for name in ("orchard", "river", "kiln")]
    print("OK  exact original slices and repeatability:", sum(len(d["rows"]) for d in docs))
    edits(*docs)
    validation(docs[1])
    compare_lookup()
