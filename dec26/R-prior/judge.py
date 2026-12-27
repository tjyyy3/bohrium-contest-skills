"""judge.py：单条主张的逐轴证据核对、覆盖判定、敏感性分析与条件可行性计算。
纯函数，不做 I/O，不联网，不替代研究者做科学判断；结论只限本次冻结协议下已筛选的记录。"""
import json
import math

try:
    from .records import verify
except ImportError:
    from records import verify

__all__ = ["evaluate"]

STATUSES = ("include", "exclude", "pending", "duplicate")
VALUES = ("=", "-", "?")
SCOPE = "结论仅限本次冻结协议下已筛选的记录，不构成全局首创、完备性或新颖性判断。"
VERDICT_NOTES = {
    "single": "至少一篇纳入记录在所有轴上被判读为等价（=），主张在本范围内已被单篇覆盖。",
    "distributed": "没有单篇全覆盖，但各轴的等价判读分散在多篇记录中，跨篇才拼齐。",
    "bounded_gap": "在已筛选范围内存在未被覆盖的轴，且没有未知格或待核记录能改变这一点；仅为有界空白。",
    "unresolved": "没有可比较的纳入记录，或未知格及待核记录仍可能补上差异，暂不能认定空白。",
}


def _fail(msg):
    raise ValueError(msg)


def _show(v):
    return json.dumps(v, ensure_ascii=False)


def _key(v, where):
    if isinstance(v, bool) or not isinstance(v, (int, str)) or v == "":
        _fail(f"{where}: record id must be a nonempty str or an int (bool not allowed), got {v!r}")
    return ("i", v) if isinstance(v, int) else ("s", v)


def _text(v, where):
    if not isinstance(v, str) or not v.strip():
        _fail(f"{where} must be a nonempty string")
    return v


def _list(v, where):
    if not isinstance(v, list):
        _fail(f"{where} must be a list")
    return v


def _num(v, where):
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        _fail(f"{where} must be a number or null, got {type(v).__name__}")
    if isinstance(v, float) and not math.isfinite(v):
        _fail(f"{where} must be finite")
    if v < 0:
        _fail(f"{where} must be nonnegative")
    return v


def _protocol(p):
    if not isinstance(p, dict):
        _fail("protocol must be an object")
    claim = _text(p.get("claim"), "protocol.claim")
    axes = _list(p.get("axes"), "protocol.axes")
    if not axes:
        _fail("protocol.axes must be nonempty")
    for i, a in enumerate(axes):
        _text(a, f"protocol.axes[{i}]")
    if len(set(axes)) != len(axes):
        _fail("protocol.axes contains duplicate axis names")
    resources = {}
    for i, r in enumerate(_list(p.get("resources", []), "protocol.resources")):
        w = f"protocol.resources[{i}]"
        if not isinstance(r, dict) or "available" not in r:
            _fail(f"{w} must be an object with name, unit and available")
        name = _text(r.get("name"), w + ".name")
        if name in resources:
            _fail(f"{w}.name duplicates {_show(name)}")
        resources[name] = {"unit": _text(r.get("unit"), w + ".unit"),
                           "available": _num(r["available"], w + ".available")}
    return claim, axes, resources


def _rows(rows):
    if not isinstance(rows, list):
        _fail("rows must be the list returned by records.records()")
    index = {}
    for i, r in enumerate(rows):
        if not isinstance(r, dict) or not all(isinstance(r.get(f), str) for f in ("text", "source", "locator")):
            _fail(f"rows[{i}] is not a normalized record (text/source/locator strings required)")
        k = _key(r.get("id"), f"rows[{i}].id")
        if k in index:
            _fail(f"rows contain duplicate id {_show(r['id'])}")
        index[k] = r
    return index


def _quotes(rows, index, quotes):
    quotes = _list(quotes, "review.quotes")
    for i, q in enumerate(quotes):
        if not isinstance(q, dict):
            _fail(f"review.quotes[{i}] must be an object")
    res = verify(rows, quotes)
    if res["duplicate_quotes"]:
        _fail("duplicate quote ids: " + ", ".join(res["duplicate_quotes"]))
    bad = [f"{q.get('id')!r}: {q.get('reason')}" for q in res["quotes"] if not q.get("ok")]
    if bad:
        _fail("quote verification failed: " + "; ".join(bad))
    qmap = {}
    for q, r in zip(quotes, res["quotes"]):
        k = _key(q["record"], f"quote {q['id']}.record")
        row = index[k]
        qmap[q["id"]] = {"id": q["id"], "record": q["record"], "key": k, "source": row["source"],
                         "locator": row["locator"], "start": r["start"], "end": r["end"], "quote": q["quote"]}
    return qmap, res


def _cells(cells, axes, k, qmap, where):
    if not isinstance(cells, dict):
        _fail(f"{where}.cells must be an object covering every axis for include records")
    missing = [a for a in axes if a not in cells]
    extra = [a for a in cells if a not in axes]
    if missing or extra:
        _fail(f"{where}.cells axis mismatch: missing {_show(missing)}, unexpected {_show(extra)}")
    out = {}
    for a in axes:
        c, w = cells[a], f"{where}.cells[{_show(a)}]"
        if not isinstance(c, dict):
            _fail(f"{w} must be an object")
        v = c.get("value")
        if not isinstance(v, str) or v not in VALUES:
            _fail(f"{w}.value must be one of = - ?")
        why = _text(c.get("why"), w + ".why")
        refs = _list(c.get("refs", []), w + ".refs")
        for ref in refs:
            if not isinstance(ref, str) or ref not in qmap:
                _fail(f"{w}.refs: unknown quote id {ref!r}")
            if qmap[ref]["key"] != k:
                _fail(f"{w}.refs: quote {ref} belongs to record {_show(qmap[ref]['record'])}, not this record")
        if v != "?" and not refs:
            _fail(f"{w}: value {v} requires at least one verified quote in refs")
        out[a] = {"value": v, "why": why, "refs": list(refs)}
    return out


def _screen(screen, axes, index, qmap):
    entries = {}
    for i, s in enumerate(_list(screen, "review.screen")):
        w = f"review.screen[{i}]"
        if not isinstance(s, dict):
            _fail(f"{w} must be an object")
        k = _key(s.get("id"), w + ".id")
        if k not in index:
            _fail(f"{w}.id {_show(s['id'])} not found in rows (type must match exactly)")
        if k in entries:
            _fail(f"{w}.id {_show(s['id'])} screened more than once")
        st = s.get("status")
        if not isinstance(st, str) or st not in STATUSES:
            _fail(f"{w}.status must be one of {', '.join(STATUSES)}")
        e = {"id": s["id"], "status": st, "reason": _text(s.get("reason"), w + ".reason")}
        if st == "duplicate":
            ok = _key(s.get("of"), w + ".of")
            if ok == k or ok not in index:
                _fail(f"{w}.of must point to another existing record")
            e["of"], e["of_key"] = s["of"], ok
        elif s.get("of") is not None:
            _fail(f"{w}.of is only allowed for duplicate records")
        cells = s.get("cells")
        if st == "include":
            e["cells"] = _cells(cells, axes, k, qmap, w)
        elif cells not in (None, {}):
            _fail(f"{w}: {st} records carry screening info only, cells must be absent")
        entries[k] = e
    missing = [_show(r["id"]) for k, r in index.items() if k not in entries]
    if missing:
        _fail("records not screened: " + ", ".join(missing))
    warnings = []
    for k, e in entries.items():
        if e["status"] == "duplicate":
            if entries[e["of_key"]]["status"] == "duplicate":
                _fail(f"duplicate {_show(e['id'])} points to another duplicate (chains and cycles are forbidden)")
            if index[k]["text"] != index[e["of_key"]]["text"]:
                warnings.append(f"版本冲突：重复记录 {_show(e['id'])} 与原记录 {_show(e['of'])} 文本不同，保留待核。")
    return entries, warnings


def _needs(needs):
    out, seen = [], set()
    for i, n in enumerate(_list(needs, "review.needs")):
        w = f"review.needs[{i}]"
        if not isinstance(n, dict) or "required" not in n:
            _fail(f"{w} must be an object with name, unit, required and basis")
        name = _text(n.get("name"), w + ".name")
        if name in seen:
            _fail(f"{w}.name duplicates {_show(name)}")
        seen.add(name)
        out.append({"name": name, "unit": _text(n.get("unit"), w + ".unit"),
                    "required": _num(n["required"], w + ".required"), "basis": _text(n.get("basis"), w + ".basis")})
    return out


def _feasibility(needs, resources):
    items = []
    for n in needs:
        r = resources.get(n["name"])
        item = dict(n, available=None if r is None else r["available"],
                    available_unit=None if r is None else r["unit"], margin=None)
        if r is None:
            item.update(status="unknown", note="协议未声明该资源")
        elif r["unit"] != n["unit"]:
            item.update(status="unknown", note="单位不一致，不做换算")
        elif r["available"] is None or n["required"] is None:
            item.update(status="unknown", note="可用量或需求量缺失")
        else:
            m = r["available"] - n["required"]
            item.update(margin=m, status="ok" if m >= 0 else "short", note="available-required")
        items.append(item)
    st = [i["status"] for i in items]
    overall = "blocked" if "short" in st else "unknown" if ("unknown" in st or not items) else "feasible"
    return {"status": overall, "items": items,
            "unused_resources": [k for k in resources if all(n["name"] != k for n in needs)],
            "rule": "逐项 available-required，同单位才比较；任一短缺即 blocked，不跨项平均或补偿。"}


def _verdict(tables, axes, pending):
    if not tables:
        return "unresolved"
    def base(t):
        if any(all(c[a] == "=" for a in axes) for c in t):
            return "single"
        if all(any(c[a] == "=" for c in t) for a in axes):
            return "distributed"
        return None
    got = base(tables)
    if got:
        return got
    optimistic = [{a: "=" if c[a] == "?" else c[a] for a in axes} for c in tables]
    return "unresolved" if pending or base(optimistic) else "bounded_gap"


def evaluate(protocol, rows, review):
    claim, axes, resources = _protocol(protocol)
    index = _rows(rows)
    if not isinstance(review, dict):
        _fail("review must be an object")
    qmap, vres = _quotes(rows, index, review.get("quotes"))
    entries, warnings = _screen(review.get("screen"), axes, index, qmap)
    feas = _feasibility(_needs(review.get("needs", [])), resources)
    counts = {s: 0 for s in STATUSES}
    for e in entries.values():
        counts[e["status"]] += 1
    pending = counts["pending"] + int(bool(warnings))
    inc = [(k, e) for k, e in entries.items() if e["status"] == "include"]
    tables = [{a: e["cells"][a]["value"] for a in axes} for _, e in inc]
    verdict = _verdict(tables, axes, pending)

    comparison, readings = [], []
    for (k, e), t in zip(inc, tables):
        row = index[k]
        comparison.append({"record": e["id"], "source": row["source"], "locator": row["locator"],
                           "study": row.get("study"), "cells": t,
                           "equivalent": [a for a in axes if t[a] == "="],
                           "different": [a for a in axes if t[a] == "-"],
                           "unknown": [a for a in axes if t[a] == "?"]})
        readings.extend(dict(e["cells"][a], record=e["id"], axis=a) for a in axes)
    closest = []
    if comparison:
        best = max((len(c["equivalent"]), -len(c["different"])) for c in comparison)
        closest = [{"record": c["record"], "equivalent_axes": c["equivalent"],
                    "missing_axes": [a for a in axes if a not in c["equivalent"]]}
                   for c in comparison if (len(c["equivalent"]), -len(c["different"])) == best]
    coverage = {a: [c["record"] for c in comparison if c["cells"][a] == "="] for a in axes}

    groups = {}
    for i, (k, _) in enumerate(inc):
        st = index[k].get("study")
        groups.setdefault(("s", st) if isinstance(st, str) and st.strip() else ("r", k), []).append(i)
    loo = []
    for g, idxs in groups.items():
        v = _verdict([t for i, t in enumerate(tables) if i not in idxs], axes, pending)
        loo.append({"study": g[1] if g[0] == "s" else None, "removed": [inc[i][1]["id"] for i in idxs],
                    "verdict": v, "changes_verdict": v != verdict})
    flips = []
    for i, t in enumerate(tables):
        for a in axes:
            if t[a] != "?":
                alt = tables[:i] + [{**t, a: "?"}] + tables[i + 1:]
                v = _verdict(alt, axes, pending)
                if v != verdict:
                    flips.append({"record": inc[i][1]["id"], "axis": a, "from": t[a], "verdict": v})

    status_by_disp = {_show(e["id"]): e["status"] for e in entries.values()}
    for g in vres["exact_duplicate_groups"]:
        if sum(1 for d in g if status_by_disp.get(_show(d)) != "duplicate") > 1:
            warnings.append(f"文本完全相同的记录未标为 duplicate：{', '.join(map(_show, g))}")
    for d in vres["empty_text_ids"]:
        warnings.append(f"记录 {d} 文本为空")
    single_possible = any(all(t[a] in ("=", "?") for a in axes) for t in tables)
    return {
        "claim": claim, "axes": axes, "scope": SCOPE, "global_novelty_claimed": False,
        "counts": counts,
        "screening": [{k2: v for k2, v in e.items() if k2 not in ("cells", "of_key")} for e in entries.values()],
        "evidence": [{k2: v for k2, v in q.items() if k2 != "key"} for q in qmap.values()],
        "readings": readings,
        "comparison": comparison,
        "closest": closest,
        "axis_coverage": coverage,
        "uncovered_axes": [a for a in axes if not coverage[a]],
        "single": [c["record"] for c in comparison if len(c["equivalent"]) == len(axes)],
        "distributed": verdict == "distributed",
        "verdict": verdict, "verdict_note": VERDICT_NOTES[verdict],
        "uncertainty": {
            "unknown_cells": [{"record": r["record"], "axis": r["axis"], "why": r["why"]}
                              for r in readings if r["value"] == "?"],
            "pending_records": [{"record": e["id"], "reason": e["reason"]}
                                for e in entries.values() if e["status"] == "pending"],
            "single_coverage_possible": verdict == "distributed" and (single_possible or pending > 0),
        },
        "sensitivity": {"leave_one_study_out": loo, "single_cell_to_unknown": flips},
        "feasibility": feas,
        "warnings": warnings,
    }
