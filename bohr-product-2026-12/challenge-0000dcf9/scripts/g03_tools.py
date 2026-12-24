#!/usr/bin/env python3
"""G03 local editing, protected history and Harbor validation."""
import argparse
import sys
from pathlib import Path

from g03_inputs import (dump, fresh, inspect_case, load_json, local, output_contract,
                        require, version_report)


def delivery(args):
    from g03_pixels import comparison, raster, same_image, verify_pair
    problems = []
    report = {}
    try:
        case = load_json(args.case)
        contract = output_contract(case)
        paths = {key: local(args.output_dir, name) for key, name in contract.items()}
        result_path = local(args.output_dir, "result.json")
        result = dict(case_id=case["case_id"], **contract)
        if args.cmd == "check":
            actual = load_json(result_path)
            require(isinstance(actual, dict), "result.json must contain an object")
            for key, value in result.items():
                require(actual.get(key) == value, f"incorrect result field: {key}")
        for key, path in paths.items():
            require(path.is_file() and path.stat().st_size, f"missing or empty: {path}")
            if key in ("figure", "comparison"):
                require(path.suffix.lower() == ".png", f"expected PNG role: {key}")
            elif path.suffix.lower() == ".png":
                raster(path, png=True)
            elif path.suffix.lower() == ".json":
                require(load_json(path), f"empty JSON: {path}")
            else:
                require(path.read_text(encoding="utf-8-sig").strip(), f"empty text: {path}")
        before, after, report = verify_pair(args, args.base, paths["figure"])
        require(report["ok"], "no visible target change or protected pixels/metadata changed")
        same_image(raster(paths["comparison"], png=True), comparison(before, after),
                   "comparison does not match before/after pixels")
        if args.cmd == "result":
            fresh(result_path, dump(result).encode())
    except (OSError, ValueError, TypeError, KeyError, SyntaxError) as exc:
        problems.append(str(exc))
    print(dump(dict(ok=not problems, problems=problems, verification=report)))
    return int(bool(problems))


def masks(p):
    p.add_argument("--allow-mask", help="full-size binary PNG, white allows")
    p.add_argument("--lock-mask", help="full-size binary PNG, white protects")
    p.add_argument("--protect", action="append", default=[], help="protected box, repeatable")
    p.add_argument("--history", help="prior receipt for edit, final receipt for verification")
    p.add_argument("--history-sha256", help="digest from the approved receipt")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for command in ("inspect", "versions"):
        p = sub.add_parser(command)
        p.add_argument("--input-root", default="/input")
        if command == "inspect":
            p.add_argument("case")
            p.add_argument("--out")
        else:
            p.add_argument("versions")
            p.add_argument("--task")
            p.add_argument("--select", help="explicit base confirmed for this round")
    p = sub.add_parser("edit")
    p.add_argument("base")
    p.add_argument("out")
    p.add_argument("--base-sha256")
    p.add_argument("--region", required=True)
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--source")
    choice.add_argument("--fill")
    p.add_argument("--source-region")
    p.add_argument("--resize", action="store_true")
    p.add_argument("--replace-alpha", action="store_true")
    p.add_argument("--receipt")
    masks(p)
    for command in ("compare", "check", "result"):
        p = sub.add_parser(command)
        if command == "compare":
            p.add_argument("before")
            p.add_argument("after")
            p.add_argument("--out")
        else:
            if command == "result":
                p.add_argument("case")
                p.add_argument("output_dir")
            else:
                p.add_argument("output_dir")
                p.add_argument("case")
            p.add_argument("--base", required=True)
        p.add_argument("--mask", help="allowed bounding box for single-step checks")
        p.add_argument("--from-root", action="store_true")
        masks(p)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "inspect":
            return inspect_case(args)
        if args.cmd == "versions":
            return version_report(args)
        require(not args.history_sha256 or args.history, "digest requires --history")
        if args.cmd in ("check", "result"):
            return delivery(args)
        from g03_pixels import compare, edit
        return edit(args) if args.cmd == "edit" else compare(args)
    except (OSError, ValueError, TypeError, KeyError, SyntaxError, ImportError,
            IndexError, AttributeError, OverflowError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
