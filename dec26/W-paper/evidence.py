"""Optional, explicit evidence checks. No inference about scientific truth."""
import csv
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re

from sources import records


def safe_file(root, name):
    if not isinstance(name, str) or not name.strip() or Path(name).is_absolute():
        raise ValueError(f"需要相对文件名 {name!r}")
    root = root.resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not path.is_file() or not path.stat().st_size:
        raise ValueError(f"文件缺失、为空或不在指定目录中 {name}")
    return path


def pairs(path, before, after, rows=None, key=None, focus=None):
    """Unweighted pairs, nonnegative sizes. Never discard a zero baseline."""
    if path.suffix.lower() not in {".csv", ".tsv"}:
        raise ValueError("配对表须为 CSV/TSV")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        table = list(csv.reader(stream, delimiter="\t" if path.suffix.lower() == ".tsv" else ",",
                                strict=True))
    if not table or len(set(table[0])) != len(table[0]) or before == after:
        raise ValueError("表为空、重名列或前后列相同")
    header = table[0]
    left, right = header.index(before), header.index(after)
    lo, hi = 2, len(table)
    if rows:
        match = re.fullmatch(r"R(\d+)(?:\.\.R(\d+))?", rows)
        if not match:
            raise ValueError("请指定数据记录，如 R2..R7")
        lo, hi = int(match[1]), int(match[2] or match[1])
    if not 2 <= lo <= hi <= len(table):
        raise ValueError("配对行范围无效")
    data = []
    for i in range(lo, hi + 1):
        row = table[i - 1]
        if len(row) != len(header):
            raise ValueError(f"R{i} 列数与表头不符")
        try:
            a, b = Decimal(row[left]), Decimal(row[right])
        except ArithmeticError as exc:
            raise ValueError(f"R{i} 有缺值或非数值") from exc
        if not a.is_finite() or not b.is_finite() or a <= 0 or b < 0:
            raise ValueError(f"R{i} 需要正基线及非负终值，均须有限")
        data.append((a, b))
    start, end = map(sum, zip(*data))
    result = dict(n=len(data), before=start, after=end, net=start - end,
                lower=sum(b < a for a, b in data), equal=sum(b == a for a, b in data),
                higher=sum(b > a for a, b in data),
                pooled=100 * (start - end) / start,
                mean=100 * sum((a - b) / a for a, b in data) / len(data))
    if key:
        index = header.index(key)
        ids = [r[index].strip() for r in table[lo - 1:hi]]
        if not all(ids) or len(set(ids)) != len(ids):
            raise ValueError("用作标识的列有空值或重复值")
        groups = {"lower": [], "equal": [], "higher": []}
        for name, (a, b) in zip(ids, data):
            groups["lower" if b < a else "higher" if b > a else "equal"].append(name)
        result["groups"] = groups
    if focus:
        if not re.fullmatch(r"R\d+", focus) or not lo <= int(focus[1:]) <= hi or len(data) < 2:
            raise ValueError("focus 须在所选数据行中，且至少保留一行")
        a, b = data[int(focus[1:]) - lo]
        result["focus_net"] = a - b
        result["without"] = 100 * ((start - a) - (end - b)) / (start - a)
        if key:
            result["focus_id"] = ids[int(focus[1:]) - lo]
    return result


def show_pairs(args):
    data = pairs(args.table, args.before, args.after, args.rows, args.key, args.focus)
    print(f"{args.before} → {args.after}   {args.rows or '全部数据行'}")
    print(" ".join(f"{k}={v}" for k, v in data.items() if k not in ("pooled", "mean", "without")))
    print("节省率(%) = 100 × (前 − 后) / 前")
    print(f"pooled 合计后计算 {data['pooled']}%    mean 逐项等权 {data['mean']}%")
    if args.focus:
        print(f"去掉 {args.focus} 后合并节省率 {data['without']}%")
    return 0


def resolve(root, anchor, cache):
    name, sep, where = anchor.partition("#")
    if not sep or not where:
        raise ValueError("缺少 #位置 " + anchor)
    path = safe_file(root, name)
    if path not in cache:
        cache[path] = dict(records(path))
    rows = cache[path]
    if where in rows:
        extract = rows[where]
    else:
        first, _, last = where.partition("..")
        if first not in rows or last not in rows:
            raise ValueError("位置不存在 " + anchor)
        keys = list(rows)
        extract = "\n".join(rows[k] for k in keys[keys.index(first):keys.index(last) + 1])
    if not extract.strip() or (path.suffix.lower() == ".json" and
                               extract in {'""', "null", "[]", "{}"}):
        raise ValueError("来源为空或区间倒置 " + anchor)
    return extract


NUMBER = r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)"
DOWN = r"降至|下降|降为|减少|缩减|减至|缩小|decreas\w*|fell|dropped|reduced"
UP = r"升至|上升|升为|增加|增至|增大|increas\w*|rose|grew"


def check_pair(root, sources, text, rule):
    anchor = rule["table"]
    if anchor not in sources:
        raise ValueError("计算所用表行未绑定到本句")
    name, _, rows = anchor.partition("#")
    values = pairs(safe_file(root, name), rule["before"], rule["after"], rows,
                   rule.get("key"), rule.get("focus"))
    metric = rule["metric"]
    if metric in {"totals", "net"}:
        unit = rule["unit"]
        if not isinstance(unit, str) or not unit.strip():
            raise ValueError("须给出总量的原单位")
        pat = rf"(?<![\d.,])({NUMBER})\s*{re.escape(unit)}(?![A-Za-z/])"
        observed = [Decimal(x.replace("−", "-")) for x in re.findall(pat, text)]
        if metric == "net":
            expected = [values["net"]]
            if "focus_net" in values:
                expected.append(values["focus_net"])
            if observed != expected or ("focus_id" in values and values["focus_id"] not in text):
                raise ValueError("总净减少量、指定行差值或标识不符")
            return
        if rule.get("count"):
            tokens = re.findall(NUMBER, text)
            if len(tokens) != 3 or Decimal(tokens[0]) != values["n"]:
                raise ValueError(f"含样本数的总量句应先写行数 {values['n']}，再写两项合计")
        a, b = values["before"], values["after"]
        if observed != [a, b]:
            raise ValueError(f"合计、单位或先后顺序不符，应为 {a} {unit} → {b} {unit}")
        falls = bool(re.search(DOWN, text, re.I))
        rises = bool(re.search(UP, text, re.I))
        if falls != (a > b) or rises != (a < b):
            raise ValueError("方向词与配对合计不符或不在支持的表达范围")
    elif metric == "groups":
        labels = rule["labels"]
        phrases = []
        for kind, items in values["groups"].items():
            if items:
                phrases.append(rule.get("join", "、").join(items) + " " + labels[kind])
        if any(phrase not in text for phrase in phrases):
            raise ValueError("分组或比较方向不符，按列顺序为 " + " / ".join(phrases))
    elif metric in {"pooled", "mean", "without"}:
        if metric == "without" and "without" not in values:
            raise ValueError("去掉单行的复算需要 focus")
        pooled = bool(re.search("合并|汇总|合计|pooled|aggregate", text, re.I))
        mean = bool(re.search("等权|逐项平均|平均|mean|average", text, re.I))
        if (pooled, mean) != (metric != "mean", metric == "mean"):
            raise ValueError("节省率的分母表述与计算口径不符或不明确")
        if not re.search(r"节省率|节约率|savings?", text, re.I):
            raise ValueError("需要明确标为节省率")
        digits = rule.get("digits", 1)
        if type(digits) is not int or not 0 <= digits <= 8:
            raise ValueError("digits 限 0 到 8")
        expected = values[metric].quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
        found = re.findall(rf"(?<![\d.,])({NUMBER})\s*[%％]", text)
        if len(found) != 1 or Decimal(found[0].replace("−", "-")) != expected:
            raise ValueError(f"{metric} 节省率应为 {expected}%")
    else:
        raise ValueError("metric 只接受 totals、pooled、mean、groups、net、without")


def review(root, draft, links, strict=False):
    if not isinstance(draft, str) or not draft.strip() or not isinstance(links, list) or not links:
        raise ValueError("证据检查需要非空稿件文本及映射数组")
    cache, problems, reminders = {}, [], []
    remaining = draft
    checked = 0
    for i, link in enumerate(links, 1):
        try:
            text = link["text"]
            if not isinstance(text, str) or not text.strip() or text not in draft:
                raise ValueError("定位片段不在当前稿中")
            if draft.count(text) > 1:
                raise ValueError("片段不唯一，请延长引文")
            remaining = remaining.replace(text, " ", 1)
            anchors = link["at"]
            if not isinstance(anchors, list) or not anchors:
                raise ValueError("缺来源定位数组 at")
            sources = {a: resolve(root, a, cache) for a in anchors}
            for anchor, quote in link.get("quotes", {}).items():
                if not quote.strip() or quote not in sources[anchor]:
                    raise ValueError("原文摘录不匹配 " + anchor)
            cites = link.get("cite", {})
            for token in re.findall(r"\[\d+\]", text):
                if token not in cites:
                    raise ValueError("缺引文绑定 " + token)
            for token, anchor in cites.items():
                if not token.strip() or token not in text or token not in sources[anchor]:
                    raise ValueError(f"引文标识 {token} 与 {anchor} 不对应")
                snippet = link.get("quotes", {}).get(anchor, sources[anchor])
                print(f"引文核读 {text[:72]} ← {anchor} {snippet[:88]}")
            if "pair" in link:
                check_pair(root, sources, text, link["pair"])
            src = " ".join(sources.values())
            if "pair" not in link:
                numbers = set(re.findall(NUMBER, re.sub(r"\[\d+\]", "", text)))
                unseen = numbers.difference(re.findall(NUMBER, src))
                if unseen:
                    reminders.append(f"第{i}项 复核派生数、编号或舍入 {sorted(unseen)}")
            if re.search(r"导致|证实|证明|必然|普遍|显著|推广到|所有人|任意|caus(e|ed|al)|proves?|significant", text, re.I):
                reminders.append(f"第{i}项 核实因果、外推或统计解释")
            checked += 1
        except Exception as exc:
            problems.append(f"第{i}项 {exc}")
    remain = re.sub(r"(?m)^#{1,6} .*$", "", remaining)
    if re.search(r"\w", remain):
        target = problems if strict else reminders
        target.append("稿中尚未映射的文字 " + " ".join(remain.split())[:110])
    print(f"定位检查 {checked}/{len(links)}，已读取 {len(cache)} 个来源文件")
    for msg in reminders:
        print("人工复核", msg)
    return problems


# The first pass works directly on documents. Literal matches are leads, not verification.
UNIT = (r"(?:bytes?|bits?|[KMGT]iB|[KMGT]B|[fpnμµumcdhkMGT]?"
        r"(?:mol|Hz|Pa|eV|W|J|K|V|A|B|g|s|m|L|l|N|Ω)|min|h|d|ppm|dB|rpm|°[CF]|[%％])")
LITERAL = re.compile(
    r"(?P<doi>10\.\d{4,9}/[A-Za-z0-9._;()/:+-]+)|(?P<cite>\[\d+\])|"
    r"(?P<num>(?<![0-9.])[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?)"
    rf"(?:[ \t]*(?P<unit>{UNIT}(?:/{UNIT})?)(?![μµA-Za-z]))?"
)


def literals(text):
    for match in LITERAL.finditer(text):
        if match["doi"]:
            raw = match["doi"].rstrip(".,)]}")
            yield raw, raw.casefold(), None, match.start()
        elif match["cite"]:
            yield match[0], match[0], None, match.start()
        else:
            number = match["num"].replace("−", "-")
            unit = (match["unit"] or "").replace("％", "%")
            yield match[0], (number, unit), Decimal(number).copy_abs(), match.start()


def locate(args):
    if args.limit < 1 or args.offset < 0:
        raise ValueError("limit 须为正，offset 不得为负")
    exact, variants = {}, {}
    for path in args.sources:
        if path.resolve() == args.draft.resolve():
            raise ValueError("稿件不能作为自身的独立证据")
        for loc, value in records(path):
            for raw, key, magnitude, pos in literals(value):
                start = max(0, min(pos - 32, len(value) - 100))
                short = value[start:start + 100].replace("\n", " ")
                if start:
                    short = "…" + short
                if start + 100 < len(value):
                    short += "…"
                item = f"{path}#{loc}  {short}"
                hits = exact.setdefault(key, [])
                if len(hits) < 3 and item not in hits:
                    hits.append(item)
                if magnitude is not None:
                    variants.setdefault(magnitude, {})[key] = None
    print("以下是字面候选。未命中可能源于计算、排版或缺材料。命中也须核对语义、列名与比较方向。")
    total = 0
    for loc, text in records(args.draft):
        seen = set()
        for raw, key, magnitude, _ in literals(text):
            if key in seen:
                continue
            seen.add(key)
            total += 1
            if total <= args.offset:
                continue
            if total > args.offset + args.limit:
                print(f"尚有内容，续读 --offset {total - 1}")
                return 0
            prefix = f"{args.draft.name}#{loc}  {raw}"
            hits = exact.get(key, [])
            others = [k for k in variants.get(magnitude, {}) if k != key]
            if hits:
                print(prefix, " 同字面")
                for hit in hits:
                    print("  " + hit)
            if others:
                print(prefix, " 同一绝对值，核对符号、单位和精度")
                for other in others[:3]:
                    print("  " + exact[other][0])
                if len(others) > 3:
                    print(f"  另有 {len(others) - 3} 种写法，需继续回查")
            if not hits and not others:
                print(prefix, " 所选材料未见")
    if total <= args.offset:
        print("未找到更多可识别的字面标记，请直接通读原文。")
    return 0
