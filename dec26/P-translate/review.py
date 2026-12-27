"""Local paper translation review. Reads only the selected texts. Python 3.10+."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

from signals import compare, sentences, term_matches

TAG = re.compile(r"^@P([1-9]\d*)(?:\s+|$)")


def blocks(spec, lines=False, *, draft=False):
    """An explicit JSON field, an array of records, or plain UTF-8 text."""
    filename, sep, pointer = spec.partition("::")
    raw = sys.stdin.read() if filename == "-" else Path(filename).read_text(encoding="utf-8-sig")
    if not sep:
        return text_blocks(raw, lines)
    data = json.loads(raw)
    nodes = [("", data)]
    if pointer and not pointer.startswith("/"):
        raise ValueError("JSON 字段路径应从 / 开始，如 case.json::/items/*/text")
    for step in pointer.split("/")[1:]:
        key = step.replace("~1", "/").replace("~0", "~")
        expanded = []
        for where, node in nodes:
            if isinstance(node, list) and step == "*":
                expanded.extend((f"{where}/{i}", v) for i, v in enumerate(node))
            elif isinstance(node, dict) and key in node:
                expanded.append((where + "/" + step, node[key]))
            elif isinstance(node, list) and step.isdigit() and int(step) < len(node):
                expanded.append((where + "/" + step, node[int(step)]))
            else:
                raise ValueError(f"字段 {where}/{step} 不存在或类型不符，请先看原始结构")
        nodes = expanded
    if len(nodes) == 1 and "/*" not in pointer:
        where, node = nodes[0]
        if isinstance(node, str):
            return text_blocks(node, lines, "#" + where + " ")
        if isinstance(node, list):
            nodes = [(f"{where}/{i}", v) for i, v in enumerate(node)]
    result = []
    for where, value in nodes:
        if draft and value is None:
            value = ""
        if not isinstance(value, str):
            raise ValueError(f"#{where} 需要文本，数组对象请指定 /*/字段名")
        result.append({"loc": "#" + where, "text": value.strip()})
    return result


def text_blocks(text, lines=False, prefix=""):
    result = []
    start, buf = 0, []
    lineno = 0
    for page, part in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\f"), 1):
        p = f"F{page}." if "\f" in text else ""
        rows = part.split("\n")
        for row in rows + [""]:
            clean = row.strip()
            if buf and (not clean or lines or TAG.match(clean)):
                loc = f"L{start}" if start == lineno else f"L{start}-{lineno}"
                result.append({"loc": prefix + p + loc, "text": "\n".join(buf)})
                buf = []
            lineno += 1
            if clean:
                if not buf:
                    start = lineno
                buf.append(row.strip("\r"))
        lineno -= 1
    return result


def source_blocks(data, joins):
    if not data:
        raise ValueError("未找到原文。检查范围、文字层或字段，不能用标题代替正文")
    if any(j < 1 or j >= len(data) for j in joins):
        raise ValueError("--join 需要原始索引中确有下一段的段号")
    source = {}
    for i, item in enumerate(data, 1):
        if not item["text"].strip():
            raise ValueError(f"{item['loc']} 原文为空，请核对材料或单独记录缺口")
        if (i - 1) in joins:
            current["text"] += "\n" + item["text"]
            current["loc"] += " + " + item["loc"]
        else:
            current = item.copy()
            source[i] = current
    return source


def pair(source, target):
    tagged = [TAG.match(x["text"].lstrip()) for x in target]
    if not any(tagged):
        if len(source) != len(target):
            raise ValueError(f"原文 {len(source)} 段、译稿 {len(target)} 段。请核对空行或 --lines。"
                             "分批或缺段时给每段译稿加 @P序号 和空格；不会按猜测错配。")
        return dict(zip(source, target))
    if not all(tagged):
        raise ValueError("部分译段有 @P 段号。请给全部译段加段号，或全部按相同顺序排列")
    paired = {}
    for label, item in zip(tagged, target):
        i = int(label[1])
        if i not in source or i in paired:
            raise ValueError(f"未知或重复的译段 @P{i}，请查原文索引")
        paired[i] = {"loc": item["loc"], "text": item["text"].lstrip()[label.end():].strip()}
    return paired


def scope_ids(scope, source, where):
    if not scope or scope == "*":
        return set(source)
    selected = set()
    for token in scope.split(","):
        m = re.fullmatch(r"P([1-9]\d*)(?:-P([1-9]\d*))?", token.strip())
        if not m:
            raise ValueError(f"{where} 范围示例 P2-P5,P8")
        a, b = int(m[1]), int(m[2] or m[1])
        if a not in source or b not in source or a > b:
            raise ValueError(f"{where} 范围与索引不符，核对接页和版本")
        selected.update(i for i in source if a <= i <= b)
    return selected


def terms(path, source):
    result = []
    if not path:
        return result
    for n, line in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = [s.strip() for s in line.split("\t")]
        if not 2 <= len(fields) <= 4 or not fields[0]:
            raise ValueError(f"词表 L{n} 应有 2 到 4 列，用制表符分隔")
        src, dst, scope, note = (fields + ["", ""])[:4]
        choices = [s.strip() for s in dst.split("|")]
        if not all(choices):
            raise ValueError(f"词表 L{n} 缺少译名")
        active = scope_ids(scope, source, f"词表 L{n}")
        result.append((src, choices, active, note))
    return result


def inspect(source, draft, glossary):
    rows = []
    seen = {}
    for i, item in source.items():
        pid = f"P{i}"
        original = item["text"]
        target = draft.get(i) if draft is not None else None
        translation = target["text"] if target else ""
        a, b = sentences(original), sentences(translation)
        alerts = []
        used = []

        def flag(where, issue, left, right):
            alerts.append(dict(at=where, check=issue, source=left, draft=right))

        def check_terms(where, s, t):
            locks = {}
            for name, choices, active, note in glossary:
                if i not in active or not (count := term_matches(s, name)):
                    continue
                used.append(dict(at=where, term=name, allowed=choices, basis=note))
                if name in locks and set(locks[name]) != set(choices):
                    flag(where, "词表范围冲突 " + name, locks[name], choices)
                locks[name] = choices
                if not t:
                    continue
                hits = sum(term_matches(t, choice) for choice in choices)
                if not hits:
                    flag(where, "核对译名 " + name, choices, [])
                elif hits < count:
                    flag(where, "术语次数或指代 " + name, [str(count)], [str(hits)])

        aligned = bool(translation.strip()) and len(a) == len(b)
        if draft is not None and not translation.strip():
            flag(pid, "缺译段", [item["loc"]], [])
        elif translation.strip():
            if not aligned:
                flag(pid, "分句数不同，按段复核", [str(len(a))], [str(len(b))])
            if original.strip() == translation.strip() and re.search(r"[A-Za-z]{4}|[\u3400-\u9fff]{2}", original):
                flag(pid, "整段原样保留", [item["loc"]], [target["loc"]])
            normalized = re.sub(r"\s+", "", translation)
            if normalized in seen and original != seen[normalized][1]:
                flag(pid, "与另一段译文相同", [seen[normalized][0]], [pid])
            seen[normalized] = (pid, original)
            if re.search(r"⟦|待核|未译|无法辨认|材料缺失|待确认", translation):
                flag(pid, "保留人工接管标记", [], [target["loc"]])

        if aligned or not translation.strip():
            units = [(f"{pid}.S{j}", s, b[j-1] if aligned else "") for j, s in enumerate(a, 1)]
        else:
            units = [(pid, original, translation)]
        for where, s, t in units:
            check_terms(where, s, t)
            if t:
                for issue, left, right in compare(s, t):
                    flag(where, issue, left, right)
        rows.append(dict(id=pid, source=item, draft=target, sentence_pairs_provisional=aligned,
                         source_sentences=a, draft_sentences=b, terms=used, alerts=alerts))
    return rows


def describe(alert):
    def listing(values):
        return " / ".join(values) if values else "∅"
    return f"{alert['at']} {alert['check']}  {listing(alert['source'])} → {listing(alert['draft'])}"


def markdown(report, by_sentence=False):
    out = ["# 原译回读" if report["draft"] else "# 原文索引", "",
           f"原文 {report['source']}　译稿 {report['draft'] or '未提供'}",
           "段句编号只用于回查。对齐和提示待复核，未提示的句子也须人工读回。", ""]
    def literal(label, value):
        # Preserve table pipes, mathematical notation and quoted Markdown literally.
        fence = "~" * max(3, 1 + max((len(m[0]) for m in re.finditer("~+", value)), default=0))
        out.extend([label, "", fence + "text", value, fence, ""])
    for row in report["blocks"]:
        pid, src, tgt = row["id"], row["source"], row["draft"]
        out.extend([f"## {pid} · {src['loc']}", ""])
        if by_sentence:
            left = [f"{pid}.S{i}  {t}" for i, t in enumerate(row["source_sentences"], 1)]
            right = [f"{pid}.T{i}  {t}" for i, t in enumerate(row["draft_sentences"], 1)]
            if row["sentence_pairs_provisional"]:
                pairs = "\n\n".join(f"{a}\n{b}" for a, b in zip(left, right))
                literal("候选句对 · 译稿 " + tgt["loc"], pairs)
            else:
                literal("原句", "\n".join(left))
                if tgt:
                    literal("译句（单独编号，按段回读） · " + tgt["loc"], "\n".join(right))
        else:
            literal("原文", src["text"])
            if tgt:
                literal("译稿 · " + tgt["loc"], tgt["text"])
        if row["terms"]:
            literal("适用词条", "\n".join(
                f"{q['at']} {q['term']} → {' | '.join(q['allowed'])}  {q['basis']}" for q in row["terms"]))
        if row["alerts"]:
            literal("复核处", "\n".join(describe(a) for a in row["alerts"]))
    return "\n".join(out)


def review(args):
    full = source_blocks(blocks(args.source, args.lines), set(args.join))
    selected = scope_ids(args.only, full, "--only")
    src = {i: x for i, x in full.items() if i in selected}
    raw = blocks(args.draft, args.lines, draft=True) if args.draft else None
    draft = None
    if raw is not None:
        tagged = any(TAG.match(x["text"].lstrip()) for x in raw)
        draft = pair(full if tagged or len(raw) == len(full) else src, raw)
    lexicon = [row for row in terms(args.terms, full) if row[2] & selected]
    rows = inspect(src, draft, lexicon)
    alerts = [a for r in rows for a in r["alerts"]]
    return {
        "source": Path(args.source.partition("::")[0]).name,
        "draft": Path(args.draft.partition("::")[0]).name if args.draft else None,
        "mode": "index" if draft is None else "tagged" if raw and TAG.match(raw[0]["text"].lstrip()) else "order",
        "blocks": rows,
        "summary": {
            "index_size": len(full),
            "scope": args.only or "*",
            "source_blocks": len(rows),
            "nonempty_drafts": sum(bool(r["draft"] and r["draft"]["text"].strip()) for r in rows),
            "alert_sites": len(set(a["at"] for a in alerts)),
            "alerts": len(alerts),
            "by_check": dict(Counter(a["check"] for a in alerts)),
            "unused_terms": [name for name, _, scope, _ in lexicon
                             if not any(u["term"] == name for i, r in zip(src, rows)
                                        if i in scope for u in r["terms"])],
        },
    }


def main():
    cli = argparse.ArgumentParser(description="按原文回读译稿；省略译稿只建索引。UTF-8，路径可接 ::/JSON/字段")
    cli.add_argument("source")
    cli.add_argument("draft", nargs="?")
    cli.add_argument("-g", "--terms", help="无表头 TSV：原词、译名，另可加范围、依据")
    cli.add_argument("-o", "--out", help="工作用的 JSON 索引或回读记录")
    cli.add_argument("--md", help="工作用的 Markdown 原译对照")
    cli.add_argument("--sentences", action="store_true", help="在 --md 中按候选句列出对照")
    cli.add_argument("--lines", action="store_true", help="每个非空行视作一段")
    cli.add_argument("--only", help="只核对指定原文段落，如 P2-P5,P8，沿用全篇编号")
    cli.add_argument("--join", action="append", default=[], type=int, help="原文该段接下一段，可重复")
    args = cli.parse_args()
    try:
        if args.sentences and not args.md:
            raise ValueError("--sentences 需要 --md 输出文件名")
        if args.source == "-" and args.draft == "-":
            raise ValueError("标准输入只能作一个输入")
        outputs = [Path(x).resolve() for x in (args.out, args.md) if x]
        inputs = [Path(x.partition("::")[0]).resolve() for x in (args.source, args.draft, args.terms) if x]
        if len(set(outputs)) != len(outputs) or set(inputs) & set(outputs):
            raise ValueError("输入和输出路径必须互不相同")
        report = review(args)
        if args.out:
            Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.md:
            Path(args.md).write_text(markdown(report, args.sentences), encoding="utf-8")
        stats = report["summary"]
        if args.only:
            print(f"全篇 {stats['index_size']} 段，本次 {args.only}")
        print(f"{report['mode']} · 原文 {stats['source_blocks']} 段，非空译段 {stats['nonempty_drafts']}，"
              f"{stats['alerts']} 条提示，{stats['alert_sites']} 处。仅供回读。")
        for row in report["blocks"]:
            if not args.draft:
                snippet = " ".join(row["source"]["text"].split())[:76]
                print(f"@{row['id']} {row['source']['loc']}  {snippet}")
                for item in row["terms"]:
                    print(f"  {item['at']} {item['term']} → {' | '.join(item['allowed'])}")
            for a in row["alerts"]:
                print(describe(a))
        if stats["unused_terms"]:
            print("未命中的词条，请查范围或词形", " / ".join(stats["unused_terms"]))
    except (ValueError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
