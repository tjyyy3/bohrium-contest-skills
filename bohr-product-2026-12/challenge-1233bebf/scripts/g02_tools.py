#!/usr/bin/env python3
"""G02 CLI. Exit 1 for failed checks, 2 for invalid input or unavailable tools."""
import argparse
import sys
from pathlib import Path

from contracts import (RASTER, check_file, contract, dump, input_paths, load_json,
                       local, read_image, sha256, validate_value)
from relations import baseline, normalize_relations, relations_table


def normalized(path):
    nodes, edges = normalize_relations(load_json(path))
    return {"nodes": nodes, "relations": edges, "baseline": baseline(nodes, edges)}


def write(directory, name, content):
    directory.mkdir(parents=True, exist_ok=True)
    local(directory, name).write_text(content + "\n", encoding="utf-8")


def cmd_inspect(args):
    case = load_json(args.case)
    specs = contract(case)
    files, problems = {}, []
    report = {"case_id": case["case_id"], "title": case.get("title", ""),
              "output_root": case.get("output_root", "/app/output"),
              "output_contract": {k: v.get("value", v) for k, v in specs.items()},
              "descriptors": specs, "input_files": files, "problems": problems}
    paths = input_paths(case)
    if not paths:
        problems.append("no input paths declared; review case manually")
    for name, (declared, sha, size) in paths.items():
        p = local(args.input_root, declared.removeprefix("/input/"))
        entry = {"declared": declared, "found": p.is_file(), "sha256_expected": sha,
                 "bytes_expected": size}
        files[name] = entry
        if not entry["found"]:
            problems.append(f"missing {declared}")
            continue
        entry.update(path=str(p), bytes=p.stat().st_size, sha256=sha256(p))
        if size is not None and entry["bytes"] != size:
            problems.append(f"{declared}: bytes mismatch")
        if sha is not None and entry["sha256"] != str(sha).lower():
            problems.append(f"{declared}: sha256 mismatch")
        try:
            if p.suffix.lower() in RASTER:
                entry.update(read_image(p))
            elif declared == case.get("task_file") or ("task_file" not in case and p.name.lower() == "task.md"):
                task = p.read_text(encoding="utf-8-sig")
                report["task_text"] = task
                report["layout_hints"] = [s for s in ("横版", "竖版", "横向", "纵向", "竖排", "横排",
                                                      "horizontal", "vertical", "portrait", "landscape")
                                          if s in task.lower()]
            elif p.suffix.lower() == ".json" and (p.stem.lower() in ("relation", "relations") or
                                                  name in ("relation", "relations")):
                report.update(normalized(p), relations_source=str(p))
            elif p.suffix.lower() == ".json":
                load_json(p)
        except (OSError, ValueError, ImportError) as exc:
            problems.append(f"{declared}: {exc}")
    report["ok"] = not problems
    if args.out:
        brief = f"# Case {case['case_id']}\n\n~~~json\n{dump(report)}\n~~~\n"
        if "baseline" in report:
            brief += relations_table(report["nodes"], report["relations"])
        write(args.out, "case_brief.md", brief)
    print(dump(report))
    return int(bool(problems))


def cmd_relations(args):
    data = normalized(args.relations)
    if args.out:
        nodes, edges = data["nodes"], data["relations"]
        write(args.out, "relations_normalized.json", dump(data))
        write(args.out, "relations_table.md", relations_table(nodes, edges))
        if not args.no_diagram and args.layout in ("horizontal", "vertical"):
            from render import render_diagram
            data["diagram"] = render_diagram(nodes, edges, args.out, args.layout, args.font)
    print(dump(data))


def verify(args):
    case = load_json(args.case)
    specs = contract(case)
    problems, checks = [], []
    report = {"problems": problems, "checks": checks, "visual_verification": "manual"}
    result = {}
    try:
        result = load_json(local(args.output_dir, "result.json"))
        if not isinstance(result, dict):
            raise ValueError("result.json must be an object")
    except (ValueError, OSError) as exc:
        problems.append(f"result.json: {exc}")
        result = {}
    if type(result.get("case_id")) != type(case["case_id"]) or result.get("case_id") != case["case_id"]:
        problems.append("missing or mismatched case_id")
    for k, spec in specs.items():
        if k not in result:
            if not spec["required"]:
                continue
            problems.append(f"missing field {k}")
        else:
            try:
                validate_value(k, spec, result[k])
            except ValueError as exc:
                problems.append(str(exc))
        if spec["type"] != "path":
            continue
        path = local(args.output_dir, spec["value"])
        try:
            info = check_file(path)
            checks.append({"key": k, "file": spec["value"], **info})
            if "width" in info:
                w, h = info["width"], info["height"]
                if (args.layout == "vertical" and w >= h) or (args.layout == "horizontal" and w <= h):
                    problems.append(f"{k}: wrong canvas orientation")
                for dim in ("width", "height"):
                    if dim in spec and spec[dim] != info[dim]:
                        problems.append(f"{k}: wrong {dim}")
        except (OSError, ValueError, ImportError) as exc:
            problems.append(f"{k}: {exc}")
    if args.relations:
        data = normalized(args.relations)
        report["relation_baseline"] = data["baseline"]
        for name in ("baseline", "relation_baseline"):
            if name in result and name not in specs:
                values = result[name]
                if not isinstance(values, dict) or any(
                    type(values.get(k)) is not int or values[k] != v for k, v in data["baseline"].items()):
                    problems.append(f"inconsistent {name}")
        if args.observed:
            from collections import Counter
            seen = normalized(args.observed)
            def inventory(graph):
                nodes = Counter((n["id"], n["label"]) for n in graph["nodes"])
                edges = Counter((e["from"], e["to"], e["direction"], e["label"]) for e in graph["relations"])
                return nodes, edges
            for what, expected, actual in zip(("nodes", "edges"), inventory(data), inventory(seen)):
                if actual != expected:
                    problems.append(f"observed {what}: missing {expected-actual}, extra {actual-expected}")
    elif args.observed:
        raise ValueError("--observed requires a reference relations file")
    return report


def cmd_check(args):
    try:
        report = verify(args)
    except (ValueError, OSError) as exc:
        report = {"problems": [str(exc)]}
    report["ok"] = not report["problems"]
    print(dump(report))
    return int(not report["ok"])


def cmd_result(args):
    case = load_json(args.case)
    specs = contract(case)
    result = {"case_id": case["case_id"]}
    missing = []
    for k, spec in specs.items():
        if spec["required"]:
            if "value" in spec:
                result[k] = spec["value"]
            else:
                missing.append(k)
    if args.write:
        if missing:
            raise ValueError(f"complete fields manually before saving: {missing}")
        for k, spec in specs.items():
            if spec["type"] == "path" and k in result:
                check_file(local(args.output_dir, result[k]))
        with local(args.output_dir, "result.json").open("x", encoding="utf-8") as f:
            f.write(dump(result)+"\n")
    print(dump({"suggested_result": result, "manual_fields": missing, "written": args.write}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    inspect = sub.add_parser("inspect")
    inspect.add_argument("case")
    inspect.add_argument("--input-root", type=Path, default=Path("/input"))
    inspect.add_argument("--out", type=Path)
    inspect.set_defaults(func=cmd_inspect)
    relations = sub.add_parser("relations")
    relations.add_argument("relations")
    relations.add_argument("--out", type=Path)
    relations.add_argument("--layout", choices=["auto", "horizontal", "vertical", "none"], default="none",
                           help="Only explicit horizontal or vertical renders a diagram")
    relations.add_argument("--font")
    relations.add_argument("--no-diagram", action="store_true")
    relations.set_defaults(func=cmd_relations)
    check = sub.add_parser("check")
    check.add_argument("output_dir", type=Path)
    check.add_argument("case")
    check.add_argument("relations", nargs="?")
    check.add_argument("--observed")
    check.add_argument("--layout", choices=["horizontal", "vertical"])
    check.set_defaults(func=cmd_check)
    result = sub.add_parser("result")
    result.add_argument("case")
    result.add_argument("output_dir", type=Path)
    result.add_argument("--write", action="store_true")
    result.set_defaults(func=cmd_result)
    args = parser.parse_args()
    try:
        return args.func(args)
    except (ValueError, OSError, ImportError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
