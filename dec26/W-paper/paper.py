"""Read sources, compare paired measurements, or preflight editable paper outputs."""
import argparse
import json
from pathlib import Path
import re
import sys

from sources import add_read, load
from evidence import locate, review, safe_file, show_pairs


def field_names(items):
    if isinstance(items, dict):
        return list(items)
    names = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("key") or item.get("field")
                if isinstance(name, str):
                    names.append(name)
    return names


TYPES = {"object": dict, "array": list, "boolean": bool, "integer": int,
         "number": (float, int), "string": str, "null": type(None)}


def shape(value, schema, label, problems):
    """Common local shape constraints only. Never follow external schema references."""
    kind = schema.get("type")
    if isinstance(kind, str) and kind in TYPES:
        if not isinstance(value, TYPES[kind]) or (kind in ("number", "integer") and type(value) is bool):
            problems.append(f"{label} 需要 {kind}")
            return
    if isinstance(schema.get("enum"), list) and value not in schema["enum"]:
        problems.append(f"{label} 不在枚举中")
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            shape(item, schema["items"], f"{label}/{i}", problems)
    if not isinstance(value, dict):
        return
    for key in field_names(schema.get("required")):
        if key not in value:
            problems.append(f"{label} 缺字段 {key}")
    props = schema.get("properties", {})
    if isinstance(props, dict):
        for key, item in value.items():
            if key not in props and schema.get("additionalProperties") is False:
                problems.append(f"{label} 多余字段 {key}")
            if isinstance(props.get(key), dict):
                shape(item, props[key], f"{label}/{key}", problems)


def contract_fields(contract):
    if isinstance(contract, list):
        return field_names(contract), "列表"
    if not isinstance(contract, dict):
        return [], "自由说明"
    if isinstance(contract.get("properties"), dict) or "$schema" in contract:
        return field_names(contract.get("required")), "schema"
    for key in ("required_fields", "fields", "required"):
        if isinstance(contract.get(key), (dict, list)):
            return field_names(contract[key]), key
    return list(contract), "字段说明"


def inspect_contract(case, result):
    if not isinstance(case, dict) or not isinstance(result, dict):
        raise ValueError("案例和结果须为对象")
    json.dumps(result, ensure_ascii=False, allow_nan=False)
    problems = []
    if "case_id" not in case:
        problems.append("原输入缺少 case_id，不能编造")
    elif ("case_id" not in result or type(case["case_id"]) is not type(result["case_id"])
          or result["case_id"] != case["case_id"]):
        problems.append("case_id 缺失、类型或值改变")
    contract = case.get("output_contract")
    names, mode = contract_fields(contract)
    print(f"合约形式 {mode}，识别 {len(names)} 个要求字段，结果含 {len(result)} 个顶层字段")
    if mode == "schema":
        shape(result, contract, "", problems)
    else:
        for key in names:
            if key not in result:
                problems.append(f"缺字段 {key}")
            elif mode == "字段说明" and isinstance(contract[key], dict):
                shape(result[key], contract[key], "/" + key, problems)
            elif mode == "字段说明" and isinstance(result[key], str) and key != "case_id":
                if result[key].strip() == str(contract[key]).strip():
                    print("人工复核 字段内容与说明相同", key)
    if not names:
        print("人工复核 没有可自动确定的必填字段，逐项对照原合约")
    for key, value in result.items():
        if value is None or (isinstance(value, str) and not value.strip()) or value in ([], {}):
            print("人工复核 空值是否有依据或属于合法空集", key)
    return problems


def get_value(data, ptr):
    if not ptr.startswith("/"):
        raise ValueError("字段定位需用 JSON Pointer，例如 /deliverable")
    for piece in ptr[1:].split("/"):
        key = piece.replace("~1", "/").replace("~0", "~")
        if isinstance(data, list):
            if not key.isdecimal():
                raise ValueError("列表索引错误 " + key)
            data = data[int(key)]
        else:
            data = data[key]
    return data


def check(args):
    case, result = load(args.case), load(args.result)
    problems = inspect_contract(case, result)
    for name in args.file:
        safe_file(args.result.parent, name)
    if args.audit or args.links or args.draft or args.field:
        ptr = args.field or "/deliverable"
        draft = get_value(result, ptr)
        if not isinstance(draft, str) or not draft.strip():
            print("需处理 所选字段应是非空稿件正文")
            return 1
        contract = case.get("output_contract")
        if isinstance(contract, dict) and ptr.count("/") == 1:
            description = contract.get(ptr[1:].replace("~1", "/").replace("~0", "~"))
            if isinstance(description, str) and description.strip() == draft.strip():
                problems.append("指定正文与合约的字段说明相同，请检查是否交了说明而非成稿")
        cjk = len(re.findall(r"[\u3400-\u9fff]", draft))
        words = len(re.findall(r"[A-Za-z]+(?:[-'][A-Za-z]+)*", draft))
        print(f"正文含标记共 {len(draft)} 字符，基本汉字 {cjk}，英文词近似 {words}，按任务另核计数范围")
        if args.draft:
            file = safe_file(args.result.parent, args.draft)
            if file.read_text(encoding="utf-8-sig").rstrip("\n") != draft.replace("\r\n", "\n").rstrip("\n"):
                problems.append("可编辑稿件与 JSON 正文不一致")
        if args.audit or args.links:
            links = load(args.links) if args.links else result["evidence_map"]
            problems.extend(review(args.root or args.case.parent, draft, links, args.cover))
    if args.cover and not (args.audit or args.links):
        raise ValueError("--cover 需要 --audit 或 --links")
    for issue in problems:
        print("需处理", issue)
    if not problems:
        print("本次所选检查未发现硬错误。仍须复核完整合约、语义支持、数据口径与版面。")
    return int(bool(problems))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    add_read(sub)
    p = sub.add_parser("locate", help="对照稿中数值、编号和 DOI 的字面候选，无需预制映射")
    p.add_argument("draft", type=Path)
    p.add_argument("sources", nargs="+", type=Path)
    p.add_argument("--limit", type=int, default=25)
    p.add_argument("--offset", type=int, default=0)
    p.set_defaults(run=locate)
    p = sub.add_parser("pairs", help="同单位非负配对数据的合计、方向及节省率")
    p.add_argument("table", type=Path)
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--rows", help="如 R2..R7，R1 是表头")
    p.add_argument("--key", help="唯一标识列，按比较方向分组")
    p.add_argument("--focus", help="指定数据行，如 R6，单独计算这行净差和移除此行后的合并率")
    p.set_defaults(run=show_pairs)
    p = sub.add_parser("check", help="核对原始 ID 和合约结构，可选稿件与来源检查")
    p.add_argument("case", type=Path)
    p.add_argument("result", type=Path)
    p.add_argument("--field", help="正文的 JSON Pointer，默认 /deliverable")
    p.add_argument("--draft", help="与正文字段核对的 UTF-8 文件，相对 result.json")
    p.add_argument("--file", action="append", default=[], help="核实存在且非空，相对 result.json，可重复")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--audit", action="store_true", help="使用结果中的 evidence_map 做定位检查")
    group.add_argument("--links", type=Path, help="独立的工作区映射 JSON 文件")
    p.add_argument("--root", type=Path, help="来源根目录，默认 case.json 所在目录")
    p.add_argument("--cover", action="store_true", help="把未定位的正文残片也报为错误")
    p.set_defaults(run=check)
    args = parser.parse_args()
    try:
        return args.run(args)
    except Exception as exc:
        print(f"执行未完成 {type(exc).__name__} {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
