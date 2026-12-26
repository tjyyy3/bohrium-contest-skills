"""Compile a reviewer-coded comparison. No search service or model calls."""
import argparse
import hashlib
import math
from itertools import combinations
from pathlib import Path
import re
import sys
from evidence import VERSION, bind, encode, fresh, load, save


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(row, n, where):
    require(isinstance(row, list) and len(row) == n, f"{where}: expected {n} columns")
    return row


def present(value):
    return isinstance(value, str) and bool(value.strip())


def label(rows):
    """Rows projected onto one claim. Test a SINGLE witness before a union."""
    if not rows:
        return "unknown"
    if any(set(row) == {"="} for row in rows):
        return "single"
    cols = list(zip(*rows))
    if all("=" in c for c in cols):
        return "distributed"
    if any(set(c) == {"-"} for c in cols):
        return "boundary"
    return "unknown"


def separators(rows, target):
    # A set distinguishes every included record only if each explicitly differs somewhere in it.
    if not rows or any("-" not in row for row in rows):
        return []
    if len(target) > 9:
        return "not run (>9 axes)"
    masks = [sum(1 << i for i, c in enumerate(row) if c == "-") for row in rows]
    keep = []
    for n in range(1, len(target)+1):
        for subset in combinations(range(len(target)), n):
            bits = sum(1 << i for i in subset)
            if any(bits & m == m for m in keep):
                continue
            if all(bits & m for m in masks):
                keep.append(bits)
    return ["".join(a for i, a in enumerate(target) if bits & (1 << i)) for bits in keep]


def project(matrix, axes, target):
    require(present(target) and len(set(target)) == len(target)
            and set(target) <= set(axes), f"bad axis subset {target!r}")
    rows = {r: "".join(matrix[r]["match"][key] for key in target) for r in matrix}
    witnesses = [r for r, code in rows.items() if set(code) == {"="}]
    unresolved = [r for r, code in rows.items() if "-" not in code and "?" in code]
    cover = {k: [r for r, code in rows.items() if code[i] == "="] for i, k in enumerate(target)}
    best = max((s.count("=") for s in rows.values()), default=0)
    state = label(list(rows.values()))
    changes, sensitive = {}, {}
    for r in rows:
        reduced = label([s for key, s in rows.items() if key != r])
        if reduced != state:
            changes[r] = reduced
        for i, axis in enumerate(target):
            if rows[r][i] == "?":
                continue
            alt = rows.copy()
            alt[r] = rows[r][:i] + "?" + rows[r][i+1:]
            effect = label(list(alt.values()))
            if effect != state:
                sensitive.setdefault(r, {})[axis] = effect
    return dict(axes=list(target), coverage=state, witnesses=witnesses, possible=unresolved,
                minimal_differences=separators(rows.values(), target), changes_if_unknown=sensitive,
                by_axis=cover, max_matches=[r for r in rows if best and rows[r].count("=") == best],
                changes_if_removed=changes)


def feasibility(budget, refs):
    out = {}
    for key, row in budget.items():
        kind, ids, demand, supply, unit, action = fields(row, 6, key)
        require(kind in ("fact", "estimate", "unknown", "block"), f"{key}: bad premise")
        require(present(unit) and present(action), f"{key}: need unit and action")
        cited = refs(ids, key) if ids != "-" else []
        require(cited or kind in ("estimate", "unknown"), f"{key}: missing source")
        nums = [x for x in (demand, supply) if x != "?"]
        require(all(type(x) in (int, float) and math.isfinite(x) and x >= 0 for x in nums),
                f"{key}: use nonnegative numbers or ?")
        margin = supply - demand if len(nums) == 2 else None
        if kind == "block":
            state = "blocked"
        elif margin is None or kind == "unknown":
            state = "verify"
        elif kind == "estimate":
            state = "projected_shortfall" if margin < 0 else "projected_fit"
        else:
            state = "shortfall" if margin < 0 else "fits"
        record = dict(basis=kind, sources=cited, need=demand, available=supply, unit=unit,
                      state=state, implication_and_next_check=action)
        if margin is not None:
            record["available_minus_need"] = margin
        out[key] = record
    return out


def context(book, sources, screening):
    """Use sibling identifiers only as review hints. A document may contain several studies."""
    def group(path, locator):
        m = re.fullmatch(r"(row \d+), col \d+ \((.*)\)", locator)
        if m:
            return (path, m[1]), m[2].casefold()
        parent, sep, field = locator.rpartition("/")
        return ((path, parent), field.casefold()) if sep and "#" in locator else (None, "")

    metadata = {"id", "record_id", "source_id", "study_id", "article_id", "paper_id",
                "uid", "pmid", "doi", "编号", "文献编号"}
    thin = metadata | {"year", "title", "authors", "url", "年份", "题名", "标题", "journal"}
    peers = {}
    for file, loc, text in book["units"].values():
        key, field = group(file, loc)
        if field in metadata and text.strip() in screening:
            peers.setdefault(key, set()).add(text.strip())
    alerts, seen = [], {}
    for r, rec in screening.items():
        only_metadata = True
        for name in rec["sources"]:
            pin = sources[name]
            file, loc, _ = book["units"][str(pin["unit"])]
            key, field = group(file, loc)
            near = peers.get(key, set())
            if near and r not in near:
                alerts.append(f"{r}/{name}: check attribution, same row has ID {sorted(near)}")
            if field not in thin:
                only_metadata = False
            if rec["action"] == "in":
                signature = (pin["unit"], *pin["span"])
                if signature in seen and seen[signature] != r:
                    alerts.append(f"{r}/{name}: same excerpt as {seen[signature]}, check independence")
                seen[signature] = r
        if only_metadata and rec["action"] == "in":
            alerts.append(f"{r}: metadata alone cannot verify findings")
    return alerts


def audit(result):
    """A compact local reading order, not an additional finding."""
    lines = ["# 研究选题复核", "", f"案例 {result.get('case_id', '')} · {result.get('status', '')}"]
    for field, name in [("decision", "建议"), ("question", "可检验问题"), ("conflict", "反证与可比性")]:
        if isinstance(result.get(field), str):
            lines.extend(["", f"**{name}**　{result[field]}"])
    lines.extend(["", "先核对身份、原句方向、比较分母和区间，再核对差异编码、资源依据和决策。", ""])
    for flag in result["review_flags"]:
        lines.append("- 待核　" + flag)
    for k, claim in result["claims"].items():
        lines.append(f"\n## {k} · {claim['assertion']} · {claim['coverage']}")
        lines.append("- 最强挑战 " + claim["strongest_challenge"] + " | " + claim["boundary_and_test"])
        lines.append("- 移除后改变分类 " + str(claim["changes_if_removed"]))
        lines.append("- 单格改为未知后改变分类 " + str(claim["changes_if_unknown"]))
        lines.append("- 最小差异组合 " + str(claim["minimal_differences"]))
    for name, group in result.get("dependence", {}).items():
        lines.append(f"\n移除组 {name} {group['records']} · {group['basis']} · {group['reason']} · "
                     + str(group["coverage_without_group"]))
    lines.append("\n## 比较条件\n")
    lines.append(" | ".join(k + " " + v for k, v in result["axes"].items()))
    lines.append("\n= 同条件　- 明确不同　? 无法判定")
    shown = set()

    def cite(names):
        for name in names:
            x = result["sources"][name]
            shown.add(name)
            lines.append(f"- [{name}] {x['file']} {x['locator']} → " + " ".join(x["quote"].split()))

    for r, rec in result["screening"].items():
        lines.append(f"\n## {r} · {rec['action']} · {rec['citation_and_reason']}")
        if r in result["comparison"]:
            row = result["comparison"][r]
            lines.append("- 编码 " + "".join(row["match"].values()) + " | " + " | ".join(row[k] for k in
                         ("task", "method", "data", "evaluation", "finding", "caveat", "signal")))
        cite(rec["sources"])
    lines.append("\n## 资源")
    for k, v in result["feasibility"].items():
        lines.append(f"\n{k} · {v['basis']} · {v['state']} · 需 {v['need']} / 有 {v['available']} {v['unit']} · "
                     + v["implication_and_next_check"])
        cite(v["sources"])
    lines.append("\n## 其余依据")
    cite([k for k in result["sources"] if k not in shown])
    if isinstance(result.get("uncertainty"), list):
        lines.append("\n## 不确定性")
        lines.extend("- " + v for v in result["uncertainty"] if isinstance(v, str))
    return "\n".join(lines) + "\n"


def compile_review(plan, book):
    expected = {"report", "pins", "screen", "axes", "compare", "claims", "limits", "record_count", "groups", "axis_order"}
    require(not plan.keys() - expected, "place case fields in report: " + str(sorted(plan.keys() - expected)))
    require(isinstance(plan.get("groups", {}), dict), "groups must be an object")
    for key in ("report", "pins", "screen", "axes", "compare", "claims", "limits"):
        require(isinstance(plan.get(key), dict), f"{key}: need an object (empty allowed)")
    sources = {}
    errors = []
    for key, pin in plan["pins"].items():
        require(present(key) and not re.search(r"\s", key), "use short pin IDs without spaces")
        try:
            sources[key] = bind(book["units"], pin)
        except ValueError as exc:
            errors.append(f"{key}: {exc}")
    require(not errors, "\n".join(errors))

    def refs(value, key):
        require(present(value), f"{key}: need pin IDs")
        ids = value.split()
        require(set(ids) <= sources.keys(), f"{key}: missing pins {sorted(set(ids)-sources.keys())}")
        return ids

    screening = {}
    for rid, row in plan["screen"].items():
        mode, reason, ids = fields(row, 3, "screen " + rid)
        require(present(mode) and (mode in ("in", "out", "hold") or mode.startswith("dup:")),
                f"{rid}: need in/out/hold/dup:ID")
        require(present(reason), f"{rid}: give a reason")
        pins = refs(ids, rid) if ids != "-" else []
        require(pins or mode == "hold", f"{rid}: unanchored screening")
        screening[rid] = dict(action=mode, citation_and_reason=reason, sources=pins)
    inc, exc, held = [[r for r, row in screening.items() if row["action"] == m]
                            for m in ("in", "out", "hold")]
    dups = []
    for rid, row in screening.items():
        if row["action"].startswith("dup:"):
            dups.append(rid)
            require(row["action"][4:] in inc + exc + held, f"{rid}: need canonical record")
    counts = dict(records=len(screening), duplicates=len(dups), distinct=len(inc)+len(exc)+len(held),
                  included=len(inc), excluded=len(exc), pending=len(held))
    expected = plan.get("record_count", len(screening))
    require(type(expected) is int and expected == len(screening), "record_count does not match screen")
    require(set(inc) == set(plan["compare"]), "included records and compare rows must match exactly")
    axes = plan["axes"]
    require(all(re.fullmatch("[A-Za-z]", a) and present(desc) for a, desc in axes.items()),
            "axes need one-letter keys and definitions")
    order = plan.get("axis_order", "".join(axes))
    require(isinstance(order, str) and len(order) == len(axes) and set(order) == set(axes),
            "axis_order must include each axis once")
    axes = {k: axes[k] for k in order}
    matrix = {}
    warnings = context(book, sources, screening)
    if len(axes) > 1 and "axis_order" not in plan:
        warnings.append(f"Verify axis order {order!r} against match strings; set axis_order before sorting keys")
    directions = {}
    if not plan["limits"]:
        warnings.append("No resource premises coded. Explain missing feasibility checks.")
    if not plan["claims"]:
        warnings.append("No claims coded. Explain which proposed comparison is missing.")
    if not inc:
        warnings.append("No included records. Coverage is unknown.")
    if held:
        warnings.append("Pending records may change the comparison: " + ", ".join(held))
    if book.get("issues"):
        warnings.append("Extraction incomplete. Inspect inventory and qualify affected claims.")
    for r in inc:
        row = plan["compare"][r]
        require(isinstance(row, list) and len(row) in (7, 8), f"{r}: need 7 or 8 columns")
        pattern, *values = row[:7]
        signal = row[7] if len(row) == 8 else "unrated"
        require(signal == "unrated" or (present(signal) and re.fullmatch(
            r"(direct|indirect|unclear)/(for|against|null|mixed|unknown)", signal)),
            f"{r}: bad signal")
        directions.setdefault(signal, []).append(r)
        require(isinstance(pattern, str) and len(pattern) == len(axes) and not set(pattern) - set("=-?"),
                f"{r}: use one = - ? per axis in declaration order")
        require(all(present(v) for v in values), f"{r}: explain missing values explicitly")
        matrix[r] = dict(zip(("task", "method", "data", "evaluation", "finding", "caveat"), values))
        matrix[r].update(match=dict(zip(axes, pattern)), sources=screening[r]["sources"], signal=signal)
    for r in screening:
        for pin in screening[r]["sources"]:
            sources[pin].setdefault("records", []).append(r)
    if "direct/for" in directions and ("direct/against" in directions or "direct/null" in directions):
        warnings.append("Discordant direct signals: compare estimands, bias and precision before synthesis.")
    claims = {}
    for key, row in plan["claims"].items():
        kind, text, subset, rival, delta = fields(row, 5, "claim " + key)
        require(all(present(v) for v in row), f"{key}: need nonempty strings")
        require(rival in inc or rival == "-", f"{key}: rival must be included")
        result = project(matrix, axes, subset)
        if inc and rival == "-":
            warnings.append(f"{key}: explain absence of an informative comparator")
        if result["witnesses"] and rival not in result["witnesses"]:
            warnings.append(f"{key}: address direct witnesses {result['witnesses']}")
        if result["possible"]:
            warnings.append(f"{key}: incomplete matches {result['possible']}, inspect missing axes")
        claims[key] = dict(kind=kind, assertion=text, strongest_challenge=rival,
                           boundary_and_test=delta, **result)
    groups = {}
    for name, data in plan.get("groups", {}).items():
        members, ids, reason = fields(data, 3, "group " + name)
        require(isinstance(members, list) and len(set(members)) == len(members) >= 2
                and set(members) <= set(inc) and present(reason), f"{name}: need distinct included IDs and basis")
        without = {}
        for cid, claim in claims.items():
            without[cid] = label(["".join(matrix[r]["match"][key] for key in claim["axes"])
                                  for r in inc if r not in members])
        groups[name] = dict(records=members, reason=reason, sources=refs(ids, name) if ids != "-" else [],
                            basis="assumption" if ids == "-" else "cited",
                            coverage_without_group=without)
    limits = feasibility(plan["limits"], refs)
    report = dict(plan["report"])
    generated = dict(sources=sources, screening=screening, counts=counts, axes=axes, comparison=matrix,
                     claims=claims, signals=directions, feasibility=limits, review_flags=warnings,
                     extraction_issues=book.get("issues", []))
    if groups:
        generated["dependence"] = groups
    require(not (generated.keys() & report.keys()), "report collides with computed fields")
    report.update(generated)
    return report


def build(root, idx, file, dest):
    book = load((idx / "index.json").read_text("utf-8-sig"))
    require(book["version"] == VERSION, "re-index with current version")
    previous = set(book["files"]) | {pair[0] for pair in book["issues"]}
    added = [p.relative_to(root).as_posix() for p in root.rglob("*")
             if p.is_file() and p.relative_to(root).as_posix() not in previous]
    require(not added, "new material, re-index: " + ", ".join(added[:5]))
    for name, checksum in book["files"].items():
        path = (root / name).resolve()
        require(root.resolve() in path.parents and hashlib.sha256(path.read_bytes()).hexdigest() == checksum,
                f"source changed, re-index: {name}")
    plan = load(file.read_text("utf-8-sig"))
    result = compile_review(plan, book)
    case = load((root / "case.json").read_text("utf-8-sig"))
    if "case_id" in case:
        require(case["case_id"] == result.get("case_id"), "case_id mismatch")
    for k in ("case_id", "status", "uncertainty", "change_records"):
        require(k in result, "missing " + k + " in report")
    require(result["case_id"] is not None and present(result["status"]), "case_id and status needed")
    payload = encode(result)
    fresh(dest, root, idx)
    save(dest / "result.json", payload)
    save(dest / "audit.md", audit(result))
    print(encode(dict(counts=result["counts"], flags=result["review_flags"], signals=result["signals"],
                      coverage={k: [v["coverage"], v["witnesses"], v["changes_if_removed"]]
                                for k, v in result["claims"].items()},
                      limits={k:v["state"] for k,v in result["feasibility"].items()})))


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "index", "plan", "new_dir"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    build(args.input, args.index, args.plan, args.new_dir)


if __name__ == "__main__":
    try:
        cli()
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        sys.exit(str(exc))
