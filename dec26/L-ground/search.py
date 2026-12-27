"""Query an immutable view. No retrieval rank is a claim of entailment."""
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache

from library import block_ids, keys, require, string, strings
from quantities import ambiguous, compatible, numeric_term, proposals, quantities, values


GLOSSARY = [s.split("|") for s in (
    "温度|temperature|temp", "时长|时间|持续时间|duration|time",
    "浓度|concentration|conc", "剂量|dose|dosage", "样本量|sample size",
    "对照|对照组|control|controls", "处理组|treatment group|treated",
    "误差|error", "标准差|standard deviation|SD", "置信区间|confidence interval|CI",
    "平均值|均值|mean|average", "中位数|median", "范围|range", "阈值|threshold",
    "检出限|检测限|limit of detection|LOD", "定量限|limit of quantification|LOQ",
    "产率|收率|yield", "回收率|recovery|recovery rate", "准确率|accuracy", "精确率|precision",
    "召回率|recall", "半衰期|half-life|half life", "质量|mass", "体积|volume",
    "压力|pressure", "流速|flow rate", "波长|wavelength", "频率|frequency",
    "重复|replicate|replicates", "基线|baseline", "孵育|孵化|incubation|incubate|incubated",
    "暴露|exposure|exposed", "未检出|not detected|undetected", "显著|significant|significantly",
    "勘误|修订|更正|correction|erratum|corrected|revised", "撤回|撤稿|retracted|withdrawn",
)]
STOP = set(("the a an to and in for as at or of which what where how much why who was are has had is "
            "did does do were on by from this that be with using under about report reported only "
            "多少 是否 哪些 什么 怎么 结果 有无 根据 以及 分别 指出 具体 哪个 哪里 如何 请问 给出 下面 对于 "
            "是否 的 是 有 和 在 与 为 中 了 吗 时 对 请 该 下 按 或").split())
CUE = re.compile(r"不(?:同于|支持|一致|显著|适用|可|是|能)|未|无效|相反|修订|排除|否认|废止|撤回|更正|例外|"
                 r"\b(?:not|except|no|failed|inactive|contrary|lower|higher|retract\w*|obsolete|"
                 r"excluded|revised|supersede\w*|negative|without|instead|however|correct\w*)\b", re.I)
CJK = r"\u3400-\u9fff"


@lru_cache(maxsize=4096)
def fold(s):
    text = unicodedata.normalize("NFKC", s).casefold()
    text = re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "", text)
    text = re.sub("(?<=["+CJK+"])\\s*\\n\\s*(?=["+CJK+"])", "", text)
    return " ".join(re.sub("[‐‑–—_]", "-", text).split())


@lru_cache(maxsize=2048)
def pattern(needle):
    start = r"(?<![a-z0-9])" if re.match(r"[a-z0-9]", needle) else ""
    end = r"(?![a-z0-9])" if re.search(r"[a-z0-9]$", needle) else ""
    return re.compile(start + re.escape(needle).replace(r"\ ", "[ -]+") + end)


def contains(needle, hay):
    return bool(needle and pattern(needle).search(hay))


def lexemes(q):
    for m in re.finditer("["+CJK+"]+|[a-zα-ω][a-zα-ω0-9]*(?:[-.][a-zα-ω0-9]+)*", fold(q)):
        token = m[0]
        if re.match("["+CJK+"]", token):
            if len(token) <= 8 and token not in STOP:
                yield token
            for i in range(len(token)-1):
                if token[i:i+2] not in STOP:
                    yield token[i:i+2]
        elif token not in STOP:
            yield token
            if "-" in token:
                yield from (s for s in token.split("-") if len(s) > 1 and s not in STOP)


def rules(groups):
    return [tuple(dict.fromkeys(map(fold, g))) for g in groups+GLOSSARY]


def concepts(q, vocab):
    text = fold(q)
    words = {}
    for word in dict.fromkeys(lexemes(q)):
        words[(word,)] = .8 if len(word) <= 2 else 1.2
    for group in vocab:
        if any(contains(w, text) for w in group):
            words[group] = 2.4
    return words


def searchable(block):
    for p in block["parts"] + block["context"]:
        if "key" in p:
            yield p["key"]
        if block["kind"] in ("record", "scalar"):
            for key in p["at"].partition("#")[-1].split("/") if "#" in p["at"] else p["at"].split("/"):
                if key and not key.isdigit():
                    yield key.replace("~1", "/").replace("~0", "~")
        yield p["text"]


def parse_query(spec):
    if isinstance(spec, str):
        spec = {"q": string(spec, "q")}
    keys(spec, "q exact all any none where paths")
    if "q" in spec:
        string(spec["q"], "q")
    require(type(spec.get("exact", False)) is bool, "exact must be boolean")
    for key in ("all", "any", "none", "paths"):
        if key in spec:
            require(strings(spec[key], key), key+" must be nonempty")
    where = spec.get("where", {})
    require(isinstance(where, dict), "where must be a dictionary")
    for k, v in where.items():
        string(k, "where key")
        require(isinstance(v, (str, int, float, bool)), "where needs scalar values")
    require(any(spec.get(k) for k in ("q", "where", "paths", "all", "any")), "empty search")
    return spec


def metadata_matches(row, where):
    for key, value in where.items():
        obj = row
        for part in key.split("."):
            if not isinstance(obj, dict) or part not in obj:
                return False
            obj = obj[part]
        if not any(type(v) is type(value) and v == value for v in (obj if isinstance(obj, list) else [obj])):
            return False
    return True


def query(idx, spec, vocab):
    cfg = parse_query(spec)
    q = cfg.get("q", "")
    exact = cfg.get("exact", False)
    if not exact:
        require(not any(ambiguous(t) for t in [q]+cfg.get("all", [])+cfg.get("any", [])+cfg.get("none", [])),
                "use unambiguous numbers in search terms or exact:true for original strings")
    amounts = [] if exact else quantities(q)
    quantity_only = len(amounts) == 1 and numeric_term(q)
    words = {} if exact or quantity_only else concepts(q, vocab)
    tests = {}
    for term in cfg.get("all", []) + cfg.get("any", []) + cfg.get("none", []):
        key = fold(term)
        numbers = quantities(term) if not exact and numeric_term(term) else ()
        alts = {key}
        for group in vocab:
            if key in group:
                alts.update(group)
        tests[term] = (numbers, alts)
    need_pairs = bool(amounts or any(nums for nums, _ in tests.values()))
    filters = cfg.get("where", {})
    paths = cfg.get("paths", [])
    require(not set(paths)-{r["path"] for r in idx["files"]}, "paths outside manifest")
    matches = []
    groups = defaultdict(lambda: defaultdict(list))
    catalog = []
    considered = {}
    same = {}
    repeats = {}
    frequencies = Counter()
    total = 0
    for row in idx["files"]:
        doc = row["doc"]
        if (paths and row["path"] not in paths) or not metadata_matches(row, filters):
            considered[doc] = "filtered"
            continue
        catalog_text = json.dumps({k: row[k] for k in ("path", "id", "version", "aliases", "meta", "role")
                                   if k in row}, ensure_ascii=False)
        if q and (q in catalog_text if exact else
                  any(contains(w, fold(catalog_text)) for group in words for w in group)):
            catalog.append(doc)
        if not row["units"]:
            considered[doc] = row["status"]
            continue
        key = (row["sha256"], row["format"], row.get("encoding", "utf-8-sig"), row.get("pointer", ""), row.get("decimal", "."))
        if key in same:
            repeats[doc] = same[key]
            considered[doc] = "same view as " + same[key]
            continue
        same[key] = doc
        considered[doc] = 0
        for ref in block_ids(row):
            block = idx["blocks"][ref]
            total += 1
            strings_here = list(searchable(block))
            joined = "\n".join(fold(t) for t in strings_here)
            nums = [v for v, _ in values(block, True)] if not exact else []

            pairs = list(proposals(block)) if need_pairs else []
            nums.extend(v for _, v in pairs)

            def test(term):
                if exact:
                    return any(term in t for t in strings_here)
                n, alts = tests[term]
                if len(n) == 1:
                    return any(compatible(n[0], v) for v in nums)
                return any(contains(w, joined) for w in alts)

            if not all(test(t) for t in cfg.get("all", [])):
                continue
            if cfg.get("any") and not any(test(t) for t in cfg["any"]):
                continue
            if any(test(t) for t in cfg.get("none", [])):
                continue
            found = {}
            for group, weight in words.items():
                hit = next((w for w in group if contains(w, joined)), "")
                if hit:
                    found[hit] = max(weight, found.get(hit, 0))
            for a in amounts:
                pair = next((v for v in nums if compatible(a, v, quantity_only)), None)
                if pair:
                    found[a[0] + "↔" + pair[0]] = 4 if a[1] != "number" else 1
            if q and not quantity_only and (any(q in t for t in strings_here) if exact else contains(fold(q), joined)):
                found[q] = 6
            if q and not found and (exact or not (cfg.get("all") or cfg.get("any"))):
                continue
            if not exact:
                for raw in cfg.get("all", []) + cfg.get("any", []):
                    if test(raw):
                        found["+"+raw] = 2
            flags = [v[0] for v in nums][:12]
            cue = CUE.search(joined)
            match = dict(ref=ref, hits=list(found), quantities=flags,
                         check=cue[0] if cue else "")
            for v, at in values(block):
                if v[1] != "number" and not v[1].startswith("literal:"):
                    groups[v[1]][(v[2], v[3])].append({"ref":ref, "at":at, "value":v[0]})
            if pairs:
                match["possible_pairs"] = [pair for pair, _ in pairs]
            frequencies.update(found.keys())
            considered[doc] += 1
            matches.append((match, found))

    def relevance(pair):
        return sum(weight * (1+math.log((total+1)/(frequencies[word]+1)))
                   for word, weight in pair[1].items())

    ranked = [m for m, _ in sorted(matches,
              key=lambda pair: (idx["blocks"][pair[0]["ref"]]["kind"] != "first-row", relevance(pair)),
              reverse=True)]
    variants = {}
    for dim, alternatives in groups.items():
        sources = {r["ref"].split(".")[0] for seq in alternatives.values() for r in seq}
        if len(sources) > 1 and len(alternatives) > 1:
            variants[dim] = [{"base":v, "qualifier":rel, "locations":locations}
                             for (v, rel), locations in alternatives.items()]
    return dict(spec=cfg, considered=considered, same_view=repeats, catalog_leads=catalog, variants=variants,
                searched_units=total, matched=len(ranked), ranked=ranked)


def run_queries(idx, plan):
    vocab = rules(plan.get("terms", []))
    return {string(k, "query id"): query(idx, spec, vocab)
            for k, spec in plan.get("queries", {}).items()}


def spread(result):
    """Front-load the best candidate per distinct source, then fill by rank."""
    first, rest, used = [], [], set()
    for item in result["ranked"]:
        doc = item["ref"].split(".")[0]
        (rest if doc in used else first).append(item)
        used.add(doc)
    return first + rest
