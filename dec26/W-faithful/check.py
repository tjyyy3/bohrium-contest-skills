"""Cross-check the default delivery against the source. No text generation."""
from collections import Counter
from pathlib import Path
import argparse
import json
import re
import sys

from word import ERRORS, quote, read

# These are leads for an editor, not a grammar of scientific notation.
CITE = re.compile(
    r"[\[［【]\s*\d+[a-z]?(?:[\s,，;；、–—−-]+\d+[a-z]?)*\s*[\]］】]"
    r"|[(（][^()（）\n]{0,105}?(?:1[5-9]|20)\d{2}[a-z]?[^()（）\n]{0,60}[)）]"
    r"|\b[A-Z][\w’'-]*(?: et al\.| and [A-Z][\w’'-]*)?\s*[(（](?:1[5-9]|20)\d{2}[a-z]?[)）]"
)
SCRIPT = r"(?:[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+|[₊₋]?[₀₁₂₃₄₅₆₇₈₉]+)"
UNIT = (r"(?:min|[kM]?Hz|mV|[kM]?Pa|lx|dB|[kcmμµnuM]?m|[mkμµn]?g|m?[lL]|[muμµn]?s|h|V|K)"
        rf"(?:{SCRIPT}|\^[+−-]?\d+)?")
NUMBER = re.compile(
    r"(?:<=|>=|[≤≥<>±≈＝=≠])?\s*[+−-]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:[eE][+−-]?\d+)?"
    rf"(?:[ \t]*(?:%|％|‰|°[CF]?|℃|{UNIT}(?:[·⋅/]{UNIT})*(?![a-zA-Z])))?|{SCRIPT}",
    re.ASCII
)
CUES = {
    "否定": r"未|无|不|非|尚缺|\b(?:not|no|never|without|neither|nor|cannot|lack\w*)\b|n['’]t\b",
    "推断": r"可能|提示|或许|推测|似乎|\b(?:may|might|could|suggest\w*|plausib\w*|possible|appear\w*)\b",
    "计划": r"拟|计划|将要|将会|即将|将于|有待|待验证|\b(?:plan\w*|propos\w*|will|intend\w*|intention\w*|would)\b",
    "升高": r"升至|升高|上升|增至|高于|更大|较大|\b(?:increas\w*|rose|higher|rising|greater)\b",
    "降低": r"降至|降低|下降|减少|减至|低于|\b(?:decreas\w*|fell|lower|falling|smaller)\b",
    "因果或确证": r"导致|造成|引起|证实|证明|驱动|\b(?:caus\w*|drove|drives?|demonstrat\w*|prove\w*|confirmed|led to)\b",
    "必要条件": r"只有|仅当|才(?:能|可|允许)|\bonly if\b|\brequir\w*\b",
    "充分条件": r"只要|即可|\bsufficient\b",
    "选择关系": r"或(?!许|然)|任选|\b(?:or|either)\b",
    "例外或范围": r"仅|只|除|例外|限于|\b(?:except\w*|only|unless|limited to|within)\b"
}


def plain(value):
    return isinstance(value, str) and bool(value.strip())


def objects(items, name):
    if not isinstance(items, list) or not items or not all(isinstance(t, dict) for t in items):
        raise ValueError(name+" 应为非空对象数组")
    return items


def scope_map(scope):
    if scope.isdecimal():
        n = int(scope)
        if not 1 <= n <= 999:
            raise ValueError("编号数量超出范围")
        return {f"E{i:02}": "" for i in range(1, n+1)}
    out = {}
    for pair in scope.split(","):
        key, sep, loc = pair.strip().partition("=")
        if not key or key in out or (sep and not loc):
            raise ValueError("请核对范围 "+pair)
        out[key] = loc
    return out


def compare(old, new):
    alerts = []
    for label, pat in (("数字/单位", NUMBER), ("引文候选", CITE)):
        left, right = ([x.strip() for x in pat.findall(t)] for t in (old, new))
        a, b = Counter(left), Counter(right)
        if a != b:
            alerts.append(f"{label} 原有差项 {dict(a-b)}，新版差项 {dict(b-a)}")
        elif left != right:
            alerts.append(label+"次序变化，核对对象与方向")
        elif pat is CITE and left:
            def surroundings(text):
                return [(text[:m.start()].rstrip()[-4:], text[m.end():].lstrip()[:4])
                        for m in CITE.finditer(text)]
            if surroundings(old) != surroundings(new):
                alerts.append("引文附近文字变化，逐条确认支持哪项主张")
    for label, regex in CUES.items():
        if bool(re.search(regex, old, re.I)) != bool(re.search(regex, new, re.I)):
            alerts.append(label+"线索变化，回读整句")
    return alerts


def audit(doc, draft, scope, locks=()):
    errors, alerts = [], []
    required = {"case_id", "result", "evidence", "status", "uncertainties"}
    if not isinstance(draft, dict) or not required.issubset(draft):
        raise ValueError("缺少外层字段 "+", ".join(sorted(required-set(draft if isinstance(draft, dict) else {}))))
    if not plain(draft["case_id"]) or (doc["case_id"] and draft["case_id"] != doc["case_id"]):
        errors.append("case_id 缺失或不符")
    evidence = draft["evidence"]
    if not isinstance(evidence, dict) or evidence.get("sha256") != doc["sha256"]:
        errors.append("evidence.sha256 与原稿不一致")
    if not isinstance(evidence, dict) or not plain(evidence.get("source")) or not plain(evidence.get("run")):
        errors.append("缺少来源说明或实际运行说明")
    if draft["status"] not in ("成功","部分完成","无法判断","失败"):
        errors.append("状态不在约定范围内")
    if not isinstance(draft["uncertainties"], list) or not all(map(plain, draft["uncertainties"])):
        errors.append("uncertainties 应为文字列表")
    if draft["status"] != "成功":
        alerts.append("非完成稿，按状态交代原因与影响")
        if not draft["uncertainties"]:
            errors.append("缺少未完成原因")
    rows = objects(draft["result"], "result")
    expected = scope_map(scope)
    if [r.get("id") for r in rows] != list(expected):
        errors.append("编号遗漏、额外、重复或与范围次序不一致")
    by_at = {p["at"]: p for p in doc["paragraphs"]}
    seen = set()
    protected = {}
    for lock in locks:
        name, sep, fixed = lock.partition("=")
        if name not in expected or (sep and not fixed):
            errors.append("锁定参数无效 "+lock)
            continue
        protected.setdefault(name, []).append(fixed)
    for row in rows:
        if not all(plain(row.get(k)) for k in ("id","at","action","reason","replacement")):
            errors.append(str(row.get("id", "?"))+" 缺少定位、动作、理由或正文")
            continue
        key, at, new = row["id"], row["at"], row["replacement"]
        if at not in by_at or at in seen or (expected.get(key) and expected[key] != at):
            errors.append(f"{key} 段锚 {at} 不存在、重复或与范围不符")
            continue
        seen.add(at)
        p = by_at[at]
        old = p["text"]
        prefix = row.get("prefix", "")
        if prefix:
            if not plain(prefix) or not old.startswith(prefix) or prefix.strip(" 【】[]()（）.．:：、\t") != key:
                errors.append(key+" 定位前缀不匹配")
                continue
            old = old[len(prefix):]
            if new.startswith(prefix):
                errors.append(key+" 已分离的定位前缀混入替换稿")
        if old.count("\n") != new.count("\n") or old.count("\t") != new.count("\t"):
            alerts.append(key+" 换行或制表符数量变化，请核对版式")
        if row["action"] not in ("edit","keep","review"):
            errors.append(key+" 动作不明")
        if row["action"] == "keep" and old != new:
            errors.append(key+" 标为保留却未逐字一致")
        if row["action"] == "edit" and old == new:
            errors.append(key+" 标为改写却未变化")
        if row["action"] == "review" and (draft["status"] == "成功" or not draft["uncertainties"]):
            errors.append(key+" 待核项与状态矛盾")
        unique = []
        for fixed in protected.get(key, []):
            if not fixed:
                if old != new:
                    errors.append(key+" 锁定文字或次数不一致")
            elif fixed not in old or old.count(fixed) != new.count(fixed):
                errors.append(key+" 锁定文字或次数不一致 "+quote(fixed))
            elif old.count(fixed) == 1:
                unique.append(fixed)
        if sorted(unique, key=old.index) != sorted(unique, key=new.index):
            alerts.append(key+" 锁定片段次序变化，回读比较对象及方向")
        for i, check in enumerate(objects(row.get("checklist"), key+" checklist"), 1):
            for field, source in (("before",old), ("after",new)):
                excerpt = check.get(field)
                if not plain(excerpt) or excerpt not in source:
                    errors.append(f"{key} 核对项 {i} 的 {field} 无法逐字定位")
            if not plain(check.get("check")):
                errors.append(f"{key} 核对项 {i} 缺少核对结论")
        alerts.extend(key+" "+s for s in compare(old, new))
        special = {"ins","moveTo","del","moveFrom","paragraph-change","object","fldChar",
                   "fldSimple","footnoteReference","endnoteReference","sym","vanish","strike"}
        if any(m[0].split("#")[0] in special for m in p["marks"]):
            alerts.append(key+" 含修订、对象、域或特殊标记，须对照原稿")
    return errors, alerts


def review(doc, rows):
    """Show the original and the proposed reading in their local context."""
    paragraphs = doc["paragraphs"]
    indexes = {p["at"]: i for i, p in enumerate(paragraphs)}
    edited = {r["at"]: r["replacement"] for r in rows if r["action"] != "review"}
    for row in rows:
        i = indexes[row["at"]]
        p = paragraphs[i]
        print(f"\n{row['id']} · {row['at']} · {row['action']}")
        print("原段", quote(p["text"]))
        for j, label in ((i-1, "上段末"), (i, "替换稿"), (i+1, "下段首")):
            if not 0 <= j < len(paragraphs) or paragraphs[j]["where"] != p["where"]:
                continue
            near = paragraphs[j]
            text = row["replacement"] if j == i else edited.get(near["at"], near["text"])
            if j != i and len(text) > 100:
                text = "…"+text[-100:] if j < i else text[:100]+"…"
            if j == i and row["action"] == "review":
                label = "待核稿"
            print(label, near["at"], quote(text))
        print("理由", row["reason"])
        for item in row["checklist"]:
            print("核对", quote(item["before"]), "→", quote(item["after"]), item["check"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", help="input.json or .docx")
    cli.add_argument("draft", help="default delivery JSON")
    cli.add_argument("--scope", required=True, help="8 for E01..E08, or A=P005,B=P008")
    cli.add_argument("--lock", action="append", default=[], help="ID for paragraph or ID=literal for a phrase")
    cli.add_argument("--review", action="store_true", help="show full pairs, reasons, checks and adjacent text")
    args = cli.parse_args()
    doc = read(args.source)
    draft = json.loads(Path(args.draft).read_text(encoding="utf-8-sig"))
    errors, alerts = audit(doc, draft, args.scope, args.lock)
    if args.review and not errors:
        review(doc, draft["result"])
    for item in errors:
        print("错误", item)
    for item in alerts:
        print("复核", item)
    print(f"{len(draft['result'])} 段，{len(errors)} 项错误，{len(alerts)} 条提示。仍须核对命题、证据归属和表达。")
    return 1 if errors else 2 if alerts else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ERRORS as e:
        sys.exit("无法完成校验："+str(e))
