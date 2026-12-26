"""Surface signals for reading, never a support classifier."""
from collections import Counter
from difflib import SequenceMatcher
import math
import re
import unicodedata

LABEL = re.compile(
    r"(?:\b(?:table|fig(?:ure)?|appendix|section|eq(?:uation)?|scheme)\.?|"
    r"[表图])\s*[A-Z]?\d+(?:\.\d+)*[a-z]?", re.I)
BRACKET = re.compile(r"\[([A-Za-z]?\d+(?:\s*[-–—,;，、]\s*[A-Za-z]?\d+)*|[A-Za-z](?:[\s,;]+[A-Za-z])*)\]")
META = re.compile(
    r"/(?:id|key|ref_id|reference_id|source_id|citation_id|doi|year|title|name|author|"
    r"version|state|status|page|section|label|date|标题|版本|状态|编号|年份|作者|页码|章节)$", re.I)
NUMBER = re.compile(
    r"(?:[<>≤≥≈=]{1,2}\s*)?[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+|"
    r"\.\d+)(?:\.\d+)?(?:[eE][+−-]?\d+)?(?:\s*/\s*\d+)?(?:\s*(?:个百分点|百分点|倍|株|批|次|周|天|例|"
    r"人|岁|个月|年|个|%|‰|°C|mg\b|kg\b|mm\b|cm\b|mL\b|ms\b|h\b|days?\b|weeks?\b|months?\b|"
    r"years?\b|percentage points?\b))?", re.I)
PATTERNS = {
    "↑": r"增加|上升|升至|增至|增产|提高|更高|上调|增长|升高|\b(?:increas\w*|higher|rose|rise|gain\w*|improv\w*)\b",
    "↓": r"减少|下降|减半|降至|减至|减产|降低|更低|下调|减小|\b(?:decreas\w*|lower\w*|fell|fall\w*|reduc\w*|declin\w*|halv\w*|saving\w*)\b",
    "neg": (
        r"并非|尚无|未能|未|不(?!同|锈钢)|没有|无(?!机|线|量纲|监督|人机)|否认|"
        r"\b(?:no|not|never|without|neither|nor|non[- ]?significant|insignificant|"
        r"insufficient|absence of|"
        r"fail(?:s|ed)? to|cannot|lack\w*)\b"),
    "force": (
        r"导致|(?<![即假])使(?!用|命|者)|引起|证实|证明|确定|必然|消除|"
        r"\b(?:caus(?:e[ds]?|ing)|led to|leads? to|prov(?:e|es|ed|en)|"
        r"demonstrat\w*|eliminat\w*|always|must)\b"),
    "relation": r"因果|\bcausal(?:ity|ly)?\b",
    "scope": (
        r"所有|每个|任何|全部|均|普遍|唯一|仅|限于|单个|至少|至多|主要|次要|\b(?:all|each|every|any|only|both|single|"
        r"at least|at most|primary|secondary)\b"),
    "limit": (
        r"显著|相关|关联|可能|提示|倾向|未见|约|观察|回顾|探索|随机|区间|双盲|对照|\b(?:significan\w*|insignificant|unclear|associat\w*|"
        r"correlat\w*|may|might|possibly|could|suggest\w*|approx\w*|explorator\w*|observ\w*|"
        r"randomi\w*|control\w*|CI|OR|RR|HR|SD|SE)\b"),
    "chain": (
        r"转引|据称|综述|报道|原始|二手|摘要|预印|更正|撤稿|撤回|\b(?:as cited|report\w*|original|review\w*|"
        r"abstract|preprint|correct\w*|retract\w*|errat\w*|withdraw\w*)\b"),
}
CUES = {k: re.compile(v, re.I) for k, v in PATTERNS.items()}

BRACKETS = str.maketrans("【】", "[]")


def brackets(text):
    return unicodedata.normalize("NFKC", text).translate(BRACKETS)


def norm(text):
    return " ".join(brackets(text).lower().split())


def ambiguous(m):
    if re.fullmatch(r"(?:18|19|20)\d{2}", m[0][1:-1]):
        return True
    return bool(re.search(r"(?:\bci|interval|range|区间|范围)[\s=:：]*$", m.string[max(0, m.start() - 20):m.start()], re.I))


def keys(text):
    out = []
    for m in BRACKET.finditer(norm(text)):
        if ambiguous(m):
            continue
        for bit in re.split(r"[,;、]", m[1]):
            span = re.fullmatch(r"(\d+)\s*[-–—]\s*(\d+)", bit.strip())
            if span and 0 <= int(span[2]) - int(span[1]) <= 60:
                out.extend(str(i) for i in range(int(span[1]), int(span[2]) + 1))
            else:
                out.append(bit.strip())
    return list(dict.fromkeys(out))

CITE_SPAN = re.compile(
    r"[\[【［][^\]】］\n]{1,90}[\]】］]"
    r"|[(（][^()（）\n]{0,100}(?:18|19|20)\d{2}[a-z]?[^()（）\n]{0,90}[)）]")


def markers(text):
    """Row-relative offsets in the original characters, including repeated markers."""
    positions = []
    for m in CITE_SPAN.finditer(text):
        if m[0][0] in "(（":
            if "=" not in m[0] and re.search(r"(?:18|19|20)\d{2}[a-z]?\s*[,;，；)）]", m[0]):
                positions.append((m.start(), m.end(), m[0]))
        elif keys(m[0]) and not ambiguous(m):
            positions.append((m.start(), m.end(), m[0]))
    return positions


def marks(text):
    plain = brackets(text)
    result = {"ref": keys(text)}
    plain = BRACKET.sub(lambda m:m[0] if ambiguous(m) else " ", plain)
    plain = LABEL.sub(" ", plain)
    plain = re.sub(r"(?<=\d)-(?=\d)", " ", plain)
    result["num"] = [re.sub(r"\s+", "", m[0]) for m in NUMBER.finditer(plain)]
    for k, rx in CUES.items():
        result[k] = [m[0] for m in rx.finditer(plain)]
    return {k: v for k, v in result.items() if v}


def changed(a, b):
    x, y = marks(a), marks(b)
    return {k: [x.get(k, []), y.get(k, [])] for k in dict.fromkeys([*x, *y]) if x.get(k) != y.get(k)}


def revise(text, old, new):
    pos = text.find(old)
    if not old or pos < 0 or text.find(old, pos + 1) >= 0:
        raise ValueError("edit needs one unique, nonempty original substring in the selected text")
    if old == new:
        raise ValueError("unchanged edit")
    return text[:pos] + new + text[pos + len(old):]


def tokens(text):
    text = BRACKET.sub(" ", norm(text))
    out = set()
    for m in re.finditer(r"[\u3400-\u9fff]+|[a-z][a-z0-9-]+|\d+(?:\.\d+)?(?:/\d+)?%?", text):
        x = m[0]
        if x[0] >= "\u3400":
            out.update(x[i:i + 2] for i in range(len(x) - 1))
        elif x not in ("the", "of", "in", "and", "or", "by", "for", "an", "with", "was", "are", "were", "to", "on", "as", "at", "from"):
            out.add(x)
    return out


def source_key(r):
    k = norm(r["key"]).strip("[]")
    if k and k != "?":
        return k
    prefix = BRACKET.match(norm(r["text"]))
    return norm(prefix[1]) if prefix and not ambiguous(prefix) else k


def passages(rows, pool=None):
    out = []
    for r in rows:
        if META.search(r["at"]):
            continue
        k = source_key(r)
        if (pool and r["file"] in pool) or (not pool and k):
            out.append((r, k, tokens(r["text"])))
    return out


def ranked(index, query, limit=3):
    """Rank by shared low-frequency terms, separating keys from alternatives."""
    q = tokens(query["text"])
    cites = keys(query["text"])
    options = []
    freq = Counter()
    for r, key, terms in index:
        if r["id"] == query["id"]:
            continue
        shared = terms & q
        freq.update(shared)
        options.append((r, key, shared))
    weights = {k: (2 if k[0].isdigit() else 1)*math.log(1 + (len(options) + 1) / (n + 1)) for k, n in freq.items()}
    ranked = sorted(options, key=lambda x:(-sum(weights[t] for t in sorted(x[2])), x[0]["id"]))
    groups = {k: [] for k in cites}
    groups["?"] = []
    for r, k, shared in ranked:
        group = k if k in cites else "?"
        if group == "?" and not shared:
            continue
        if len(groups[group]) < limit:
            groups[group].append((r, sorted(shared)))
    return groups


def compare_cues(text, evidence, key=""):
    """Questions for the reviewer. A difference is not necessarily a defect."""
    a, b = marks(text), marks(evidence)
    out = {}
    if key and key != "?" and a.get("ref") and key not in a["ref"]:
        out["different key"] = key
    numbers = Counter(a.get("num", [])) - Counter(b.get("num", []))
    if numbers:
        out["unmatched numeric strings"] = list(numbers.elements())
    arrows = {"↑", "↓"}
    left = arrows.intersection(a)
    right = arrows.intersection(b)
    if left and right and not left.intersection(right):
        out["opposing direction cues"] = True
    if ("neg" in a) != ("neg" in b):
        out["check negation"] = True
    for k in ("scope", "force", "limit", "chain"):
        if bool(a.get(k)) != bool(b.get(k)):
            out[k + " only in"] = "draft" if a.get(k) else "source"
    return out


def candidates(rows, query, pool=None, limit=3):
    return ranked(passages(rows, pool), query, limit)


def wording(a, b):
    """Small visible contrasts, excluding table labels and citation tokens."""
    def words(s):
        t = LABEL.sub(" ", BRACKET.sub(" ", norm(s)))
        return re.findall(r"[\u3400-\u9fff]|[a-z]+|\d+(?:[./]\d+)?%?", t)[:150]
    def piece(seq):
        return re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])", "", " ".join(seq))[:70]
    x, y = words(a), words(b)
    return [[piece(x[i:j]), piece(y[k:l])] for tag, i, j, k, l in
            SequenceMatcher(None, x, y, autojunk=False).get_opcodes() if tag != "equal"][:5]
