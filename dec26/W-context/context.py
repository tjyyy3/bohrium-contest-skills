"""Read once for review, then verify the same sources and render a case result."""
import argparse
import json
import re
import sys
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from source import binding, choose, describe, digest, encoded, locate, offsets, prepare, proposal, required, unique, write

VERSION = "1.1"
KEEP = {"必要", "无实害", "须原样保留"}
CHANGE = {"冗余": "仅精简重复包装", "越界": "仅收回超出证据的断言", "歧义": "仅澄清歧义或误导关系"}
FIELDS = ("feature", "function", "why", "readability", "precision", "protect")
ERRORS = (ValueError, KeyError, TypeError, AttributeError, OSError, ParseError, BadZipFile, IndexError)


def blank(src, cid):
    return dict(id=cid, anchor=proposal(src, cid), basis=[], finding="", focus=[],
                **dict.fromkeys(FIELDS, ""))


def sheet(src, count=None):
    return dict(snapshot=src["info"]["snapshot"], checked=False,
                count=count or src["meta"].get("candidate_count") or 0,
                scope=[], retain=src["locked"], preserve=[], uncertainties=[], unresolved={},
                labels={}, ignored={},
                items=[blank(src, cid) for cid in src["suggested"]])


def locations(src, pins, label):
    if not isinstance(pins, list) or not pins:
        raise ValueError(label + " 需要原文定位")
    return [locate(src, p) for p in pins]


def overlaps(point, key, start, end):
    return point["ref"] == key and point["start"] < end and point["end"] > start


def check_word(src, cid, anchors, group):
    # Only bind unambiguous native ranges. A table of IDs by itself is not an anchor.
    yellow = {k: m["yellow"] for k, m in src["marks"].items() if m["yellow"]}
    inline = re.compile(r"[\[【〔（(]\s*" + re.escape(cid) + r"\s*[\]】〕）)]")
    tagged = [k for k in src["hints"].get(cid, []) if inline.search(src["blocks"][k])
              and (k in yellow or not yellow and src["marks"][k]["where"] == "正文")]
    if len(tagged) == 1 and anchors[0]["ref"] != tagged[0]:
        raise ValueError("请核对正文中唯一的括号编号与候选段")
    for a in anchors:
        if cid in a["quote"]:
            raise ValueError("短引只取表达，不包含编号标签")
        if yellow:
            spans = yellow.get(a["ref"], [])
            if not any(overlaps(a, a["ref"], l, r) for l, r in spans):
                raise ValueError("候选未对应原文黄标")
            for pos, char in enumerate(a["quote"], a["start"]):
                if char.isalnum() and not any(l <= pos < r for l, r in spans):
                    raise ValueError("候选包含黄标之外的正文")
    linked = binding(src, cid)
    if linked:
        key, start, end = linked
        check = anchors[:1] if group and group.get("label_on") == "first_member" else anchors
        if not any(overlaps(x, key, start, end) for x in check):
            raise ValueError("编号与相邻标记或原生批注位置不符")
        if not group and [start, end] in yellow.get(key, []):
            if len(anchors) != 1 or anchors[0]["start"] < start or anchors[0]["end"] > end:
                raise ValueError("超出编号与唯一黄标共同范围")


def check_group(src, group, anchors, basis):
    key = anchors[0]["ref"]
    text = src["blocks"][key]
    if (any(a["ref"] != key for a in anchors) or group["paragraph_anchor"] not in text
            or [a["quote"] for a in anchors] != group["members"]
            or any(a["end"] > b["start"] for a, b in zip(anchors, anchors[1:]))):
        raise ValueError("同组须同段、段锚相符、成员齐全且有序")
    for i, item in enumerate(anchors):
        left = item["end"]
        right = anchors[i + 1]["start"] if i + 1 < len(anchors) else len(text)
        if not any(overlaps(b, key, left, right) and re.search(
                r"\w", text[max(left, b["start"]):min(right, b["end"])]) for b in basis):
            raise ValueError("请补组员后方的内容依据 " + item["quote"])


def verify_item(src, row, keep, preserve):
    cid = row["id"]
    data = {key: required(row.get(key), key) for key in FIELDS}
    finding = row["finding"]
    if finding not in KEEP and finding not in CHANGE:
        raise ValueError("finding 无效")
    revise = finding in CHANGE
    if cid in keep and revise:
        raise ValueError("违反原样保留约束")
    if finding == "须原样保留" and cid not in keep:
        raise ValueError("请核实并在 retain 标明原样保留约束")
    anchors = locations(src, row["anchor"], "候选")
    basis = locations(src, row["basis"], "依据")
    if any(a["where"].startswith("批注") for a in anchors):
        raise ValueError("批注是说明，候选须定位到原稿")
    if all(any(b["ref"] == a["ref"] and a["start"] <= b["start"] and b["end"] <= a["end"]
               for a in anchors) for b in basis):
        raise ValueError("请补能说明功能或边界的上下文，不要仅复抄候选")
    group = src["groups"].get(cid)
    spec = src["listed"].get(cid, {})
    ref = choose(spec, "ref", "paragraph_id", "paragraph", "段号")
    quote = choose(spec, "quote", "text", "span", "anchor", "片段", "原文")
    if ref is not None and any(a["ref"] != str(ref) for a in anchors):
        raise ValueError("与清单段号不符")
    if src["word"]:
        check_word(src, cid, anchors, group)
    if group:
        check_group(src, group, anchors, basis)
    elif isinstance(quote, str) and quote:
        if len(anchors) != 1 or anchors[0]["quote"] != quote:
            raise ValueError("候选引文与清单不符")
        if "occurrence" in spec and locate(src, [anchors[0]["ref"], quote, spec["occurrence"]]) != anchors[0]:
            raise ValueError("候选序位不符")
    wanted = spec.get("required_refs", [])
    if not isinstance(wanted, list) or set(wanted) - {x["ref"] for x in basis}:
        raise ValueError("未引用清单指定的必要语境")
    focus = row.get("focus", [])
    if not isinstance(focus, list) or bool(focus) != revise:
        raise ValueError("仅修改项填写 focus 数组")
    for part in focus:
        required(part, "处理对象")
        found = [(a["ref"], a["start"] + pos) for a in anchors for pos in offsets(a["quote"], part)]
        if not found:
            raise ValueError("处理对象不在候选内")
        if any(overlaps(lock, k, pos, pos + len(part)) for lock in preserve for k, pos in found):
            raise ValueError("处理对象触及锁定原文")
    if revise:
        direction = CHANGE[finding] + "（" + "、".join("「" + p + "」" for p in focus) + "），须保留" + data["protect"]
    else:
        direction = "原样保留，保护" + data["protect"]
    return {"id": cid, "feature": data["feature"], "verdict": "应修改" if revise else "应保留",
            "function": data["function"], "evidence": {"anchor": anchors, "basis": basis},
            "reason": data["why"], "readability": data["readability"], "precision": data["precision"],
            "direction": direction}


def envelope(info, results, state, reason, uncertainties, **extra):
    case = info.get("case_id", "")
    return {"case_id": case, "result": results,
            "evidence": {"source": {k: v for k, v in info.items() if k != "case_id"},
                         "tool_version": VERSION, **extra},
            "status": {"state": state, "reason": reason}, "uncertainties": uncertainties}


def render(src, notes):
    if notes["snapshot"] != src["info"]["snapshot"]:
        raise ValueError("输入或公共说明已变化，请重新 read")
    if notes.get("checked") is not True:
        raise ValueError("未确认候选清单、范围及原文")
    items = notes["items"]
    ids = [required(r["id"], "候选 ID") for r in items]
    unresolved = notes.get("unresolved", {})
    if not isinstance(unresolved, dict):
        raise ValueError("unresolved 应为 ID 到缺项及影响的映射")
    roster = ids + list(unresolved)
    unique(roster, "ID")
    if not roster:
        raise ValueError("无候选，请核对原稿与清单")
    if src["explicit"] and set(roster) != set(src["listed"]):
        raise ValueError("ID 与清单不符，漏项或越界")
    labels = {}
    ignored = notes.get("ignored", {})
    if not src["explicit"]:
        hints = set(src["hints"])
        if set(ignored) - hints or set(ignored) & set(roster) or hints - set(ignored) - set(roster):
            raise ValueError("文内编号未逐一核对。确非候选的编号须在 ignored 逐项说明")
        for cid, reason in ignored.items():
            required(reason, cid + " 排除依据")
        for cid in set(roster) - hints - set(src["groups"]):
            pin = locate(src, notes.get("labels", {}).get(cid))
            if pin["quote"] != cid:
                raise ValueError("自定义 ID 须给出原文清单中的准确编号位置")
            labels[cid] = pin
    if src["groups"].keys() - set(roster):
        raise ValueError("遗漏分组候选")
    n = notes.get("count", 0)
    for count in (n, src["meta"].get("candidate_count", 0)):
        if type(count) is not int or count not in (0, len(roster)):
            raise ValueError("与已知候选总数不符")
    retain = set(notes.get("retain", [])) | set(src["locked"])
    if retain - set(roster):
        raise ValueError("retain 有范围外 ID")
    scope = [locate(src, p) for p in notes.get("scope", [])]
    preserve = [locate(src, p) for p in [*src["meta"].get("locked_spans", []), *notes.get("preserve", [])]]
    if items and src["word"] and not scope and not choose(src["meta"], "scope", "编辑范围"):
        raise ValueError("请引用 Word 作者范围依据，或在输入 scope 标明已知范围和出处")
    concerns = notes.get("uncertainties", [])
    if not isinstance(concerns, list):
        raise ValueError("uncertainties 须用数组")
    concerns = [required(x, "不确定性") for x in concerns] + src["warnings"]
    for cid, reason in unresolved.items():
        concerns.append(cid + "：" + required(reason, "缺项及影响"))
    results, errors = [], []
    for row in items:
        try:
            results.append(verify_item(src, row, retain, preserve))
        except (ValueError, KeyError, TypeError, IndexError) as e:
            errors.append(row["id"] + " " + str(e))
    if errors:
        raise ValueError("\n".join(errors))
    state = ("部分完成" if results else "无法判断") if unresolved else "成功"
    reason = f"完成 {len(results)}/{len(roster)} 项，未决 {len(unresolved)} 项"
    return envelope(src["info"], results, state, reason, concerns, scope=scope,
                    retain=sorted(retain), protected_spans=preserve, unresolved=unresolved,
                    labels=labels, ignored=ignored)


def receipt(dest, info, stage, status, artifacts):
    record = {"stage": stage, "version": VERSION, "python": sys.version.split()[0],
              "input": info, "status": status,
              "sha256": {k: digest(p.read_bytes()) for k, p in artifacts.items()}}
    write(dest / (stage + ".json"), encoded(record))


def start(path, dest, count=None):
    if any((dest / name).exists() for name in ("source.txt", "notes.json", "extract.json", "blocked.json")):
        raise ValueError("工作文件已存在，请用新的工作目录")
    info = {}
    try:
        src = prepare(path, info)
    except ERRORS as e:
        failure = envelope(info, [], "无法判断", str(e), [str(e)])
        write(dest / "blocked.json", encoded(failure))
        receipt(dest, info, "extract", failure["status"], {"blocked": dest / "blocked.json"})
        print("无法判断，见 blocked.json", e)
        return 2
    write(dest / "source.txt", describe(src))
    write(dest / "notes.json", encoded(sheet(src, count)))
    receipt(dest, info, "extract", "待人工或 Skill 复核", {"source": dest / "source.txt", "draft": dest / "notes.json"})
    print(src["info"]["case_id"], "段与批注", len(src["blocks"]), "候选提示", src["suggested"],
          "分组", list(src["groups"]), "需复核", src["warnings"])
    return 0


def finish(path, notes, out):
    src = prepare(path, {})
    protected = {p.resolve() for p in [*src["originals"], notes]}
    protected.update((notes.parent / name).resolve() for name in ("source.txt", "notes.json", "extract.json", "blocked.json"))
    targets = {out.resolve(), (notes.parent / "review.json").resolve()}
    if len(targets) != 2 or targets & protected:
        raise ValueError("结果与原始文件、复核表或运行记录重名。请另选结果路径")
    result = render(src, json.loads(notes.read_text(encoding="utf-8-sig")))
    write(out, encoded(result))
    receipt(notes.parent, src["info"], "review", result["status"], {"notes": notes, "result": out})
    print(result["status"])
    return 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmds = cli.add_subparsers(dest="cmd", required=True)
    reader = cmds.add_parser("read")
    reader.add_argument("input", type=Path)
    reader.add_argument("dir", type=Path)
    reader.add_argument("--count", type=int)
    check = cmds.add_parser("finish")
    check.add_argument("input", type=Path)
    check.add_argument("notes", type=Path)
    check.add_argument("out", type=Path)
    a = cli.parse_args()
    try:
        if a.cmd == "read":
            return start(a.input, a.dir, a.count)
        return finish(a.input, a.notes, a.out)
    except ERRORS as e:
        print("未生成新结果，请核实：", e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
