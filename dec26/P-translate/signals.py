"""Heuristics for review, never a semantic verdict."""
from collections import Counter
import re

MATH = re.compile(
    r"\$\$[\s\S]*?\$\$|(?<!\\)\$[^$\n]+\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]"
    r"|\\begin\{(equation\*?|align\*?|gather\*?)\}[\s\S]*?\\end\{\1\}"
)
ABBR = re.compile(r"(?:\b(?:figs?|eqs?|tabs?|refs?|dr|prof|sec|no|vol|vs|pp|i\.e|e\.g|al)|\b[A-Z])\.$")
# Caption labels and inline references are not sentence boundaries.
LABEL = re.compile(r"(?:fig(?:ure)?|table|图|表)\.?\s*S?\d+[a-z]?[.。]$", re.I)
BREAK = re.compile(r"""[。！？!?]+[”’"』」]*|[.]+[”’"]*(?=\s|$|[\u3400-\u9fff])""")


def sentences(text):
    """Conservative suggestions. Keep rows of a pipe table separate."""
    parts = []
    def add(piece):
        piece = piece.strip()
        if piece:
            parts.append(piece)

    def prose(piece):
        shadow = MATH.sub(lambda m: "M" * len(m[0]), piece)
        pos = 0
        for m in BREAK.finditer(shadow):
            before = shadow[pos:m.end()].strip()
            if ABBR.search(before.lower()) or LABEL.fullmatch(before):
                continue
            add(piece[pos:m.end()])
            pos = m.end()
        add(piece[pos:])

    buf = []
    for line in text.split("\n"):
        if "|" in line and not MATH.search(line):
            prose("\n".join(buf))
            buf = []
            add(line)
        else:
            buf.append(line)
    prose("\n".join(buf))
    return parts


def term_matches(text, term):
    """ASCII words have boundaries even when adjacent to Han characters."""
    left = r"(?<![A-Za-z0-9_])" if re.match("[A-Za-z0-9_]", term) else ""
    right = r"(?![A-Za-z0-9_])" if re.search("[A-Za-z0-9_]$", term) else ""
    rx = r"\s+".join(re.escape(word) for word in term.split())
    return len(re.findall(left + rx + right, text, 0 if any(c.isupper() for c in term) else re.I))


SUB = "₀₁₂₃₄₅₆₇₈₉₊₋"
SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻"
VARS = re.compile(
    r"(?<![A-Za-z])[A-Za-zα-ωΑ-ΩΔ]+(?:[" + SUB + SUP + r"]+|[_^](?:\{[^{}\s]+\}|[+\-]?[a-zA-Z0-9]+))+"
)
CITE = re.compile(
    r"\[\s*\d+(?:\s*[,;–—-]\s*\d+)*\s*\]|\\(?:cite\w*|ref|eqref|label)\{[^{}]+\}"
)
REF = re.compile(
    r"(?:(?<![A-Za-z])(fig(?:ure)?s?|tables?|tab|eq(?:uation)?s?|sections?|sec)\.?|"
    r"(图|表|公式|方程|式|节))\s*\(?\s*([Ss]?\d+(?:\.\d+)*)(?:([a-z](?:[–-][a-z])?)(?![a-z])|\s*\(([a-z](?:\s*[、,–-]\s*[a-z])*)\))?\s*\)?", re.I
)
MORE_REF = re.compile(r"\s*(?:and|or|和|与|及|、|或|,|[–-])\s*([Ss]?\d+(?:\.\d+)*[a-zA-Z])(?![A-Za-z])", re.I)
VERSION = re.compile(r"(?<![A-Za-z])(?:v(?:er(?:sion)?)?\.?|版本)\s*(\d+(?:\.\d+)*[a-z]?)(?![A-Za-z0-9])", re.I)
NUM = r"(?:\d+(?:\.\d+)?|\.\d+)"
EXP = r"(?:[eE][+\-]?\d+|\s*[×x·]\s*10\s*(?:\^\s*(?:\{[+\-]?\d+\}|[+\-]?\d+)|[" + SUP + r"]+))?"
UNIT = (
    r"(?:°\s*[CF]|°|%|‰|ppm|ppb|rpm|dB|eV|mmHg|"
    r"(?:[yzafpnμumcdhkMGT]?)(?:mol|rad|Hz|Pa|[mgsKAFWJVNHCLlTΩSB]|cd|ohm|bar|Wb|lm|lx|M)"
    r"|min|hr|h|s|d|μ|Å|bit|bytes?)(?![A-Za-z])"
    r"(?:\^?\{?[+\-]?\d+\}?|[" + SUP + r"]+)?"
)
UNITS = UNIT + r"(?:(?:\s*[/·⋅]\s*|[ \t]+)" + UNIT + r")*"
UNIT_LABEL = re.compile(r"(?:[\[(]\s*(" + UNITS + r")\s*[\])]|[\])]\s*(" + UNITS + r"))")
QUANTITY = re.compile(
    r"(?:(?P<rel>[<>≤≥=≠≈~])\s*)?(?:(?P<sign>[±+–\-])\s*)?"
    r"(?P<num>" + NUM + EXP + r")(?:\s*(?P<unit>" + UNITS + r"))?"
)
ATOM = r"(?:[a-zA-Zα-ωΑ-Ω]{1,3}(?:[" + SUP + SUB + r"]+|[_^][a-zA-Z0-9]+)?|" + NUM + r")"
PLAIN_MATH = re.compile(r"(?<![a-zA-Z0-9])" + ATOM + r"\s*=\s*" + ATOM +
                        r"(?:\s*[-+*/×·÷]\s*" + ATOM + r")+(?![a-zA-Z0-9])")
STAT = re.compile(
    r"(?<![A-Za-z])([pPqQnrNFt]|[pP][-_ ]?(?:adj|value)|[pP]值|α|β|ρ|χ²|R²)\s*"
    r"(<=|>=|!=|[<>≤≥=≠≈~])\s*([+\-]?" + NUM + EXP + r")", re.I
)


def compact(s):
    return re.sub(r"\s+", "", s)


def unit_name(s):
    s = re.sub(r"°\s+", "°", s)
    s = re.sub(r"\s*([/·⋅])\s*", r"\1", s)
    return re.sub(r"\s+|⋅", "·", s)


def facts(text):
    """Take each protected span once. Keep individual signs, multiplicities and order."""
    seen = {}
    def take(label, value):
        seen.setdefault(label, []).append(value)

    def mask(pattern, label, fn, s):
        def collect(m):
            take(label, fn(m))
            return " " * len(m[0])
        return pattern.sub(collect, s)

    def reference(m):
        label = (m[1] or m[2]).lower()
        kind = ("图" if label.startswith(("fig", "图")) else
                "表" if label.startswith(("tab", "表")) else
                "节" if label.startswith(("sec", "节")) else "式")
        return kind + m[3] + compact(m[4] or m[5] or "").replace("–", "-").replace("、", ",")

    s = mask(MATH, "公式", lambda m: re.sub(r"\s*([=+*/^{}_\-])\s*", r"\1", m[0]), text)
    s = s.translate(str.maketrans("−μ％＜＞＝（）［］，", "-μ%<>=()[],")).replace("µ", "μ").replace("℃", "°C")
    s = s.replace("<=", "≤").replace(">=", "≥").replace("!=", "≠")
    for match in PLAIN_MATH.finditer(s):
        take("行内算式", compact(match[0]))
    # Preserve subsequent panel letters as well, e.g. "Figs. 3a and 3b".
    def references(text):
        cursor = 0
        chunks = []
        for match in REF.finditer(text):
            if match.start() < cursor:
                continue
            chunks.append(text[cursor:match.start()])
            first = reference(match)
            take("图表式节", first)
            cursor = match.end()
            while extra := MORE_REF.match(text, cursor):
                take("图表式节", first[0] + extra[1])
                cursor = extra.end()
            chunks.append(" ")
        return "".join(chunks) + text[cursor:]
    s = references(s)
    s = mask(VERSION, "版本", lambda m: m[1], s)
    for m in UNIT_LABEL.finditer(s):
        label = unit_name(m[1] or m[2])
        # Isolated (A), (B), (s) etc. can label groups or panels in prose.
        if m[1] and len(label) == 1 and not any(c in s for c in "|\t"):
            continue
        take("表头或括号单位", label)
    # Brackets immediately following an interval label can contain integer endpoints.
    s = re.sub(r"(?i)(\bCI|置信区间|confidence interval)\s*(?:为|是|was|is)?\s*\[([^\]\n]*)\]",
               lambda m: m[1] + " (" + m[2] + ")", s)
    s = mask(CITE, "引文或标签", lambda m: re.sub("[–—]", "-", compact(m[0])), s)
    for letter in re.findall(r"(?!μ[A-Za-z])[α-ωΑ-Ωϑϕϵ]", s):
        take("希腊字母", letter)
    for m in STAT.finditer(s):
        take("统计绑定", re.sub(r"^[pP](?:值|[-_ ]?value)?$", "p", m[1]) + m[2] + compact(m[3]))
    def indexed(m):
        take("上下标", m[0])
        return m[0] if re.fullmatch(UNIT, m[0]) else " " * len(m[0])
    s = VARS.sub(indexed, s)
    s = re.sub(r"(?<=\d)[–-](?=\d)", "–", s)
    for m in QUANTITY.finditer(s):
        sign, number = m["sign"] or "", compact(m["num"])
        if sign == "-" and m.start("sign") and s[m.start("sign") - 1].isdigit():
            sign = "–"
        take("数值与单位", (m["rel"] or "") + sign + number + unit_name(m["unit"] or ""))
    return seen


# These are symmetric reading cues. Even an exact match does not settle scope.
CUES = {
    "证据表述": r"\b(?:evidence|ruled? out|exclude[sd]?)\b|证据|排除",
    "否定": r"\b(?:not|never|no|neither|nor|absent|unclear|unresolved|unavailable|rather than|without|cannot|failed to|lack of|absence of|non-significant|insignificant|unable to)\b|n['’]t\b|不|无|未|没有|没能|并非|而非|缺乏|无法",
    "不确定性": r"\b(?:may|might|could|suggests?|suggested|possibly|probably|likely|appears?|seems?|potentially|tentative)\b|可能|提示|或许|似乎|有望|尚难|推测|或可|倾向于|也许|初步",
    "限定": r"\b(?:only|solely|exclusively|alone|restricted to|limited to)\b|仅|只|限于|单独|唯有|(?:后|时|方)才|后[，,][^。；]{0,20}才",
    "必要条件": r"\bonly (?:if|when|for)\b|只有|仅当|仅在[^。，；]{0,30}时",
    "除非": r"\bunless\b|除非|若非|如果不",
    "最低界": r"\b(?:at least|no less than|not less than)\b|至少|不低于|不少于|≥|>=",
    "最高界": r"\b(?:at most|no more than|not more than)\b|至多|最多|不高于|不超过|≤|<=",
    "顺序对应": r"\brespectively\b|分别|依次",
    "前者": r"\bthe former\b|前者",
    "后者": r"\bthe latter\b|后者",
    "相关": r"\b(?:associated (?:with|to)|association|correlat(?:es?|ed|ion)|related to)\b|相关|有关|关联",
    "因果": r"\b(?:caus(?:e[ds]?|al|ality)|due to|leads? to|led to|results? in|resulted in|because)\b|导致|引起|造成|归因|因为|因果|使得|原因",
    "下降": r"\b(?:decreas(?:e[ds]?|ing)|reduc(?:e[ds]?|tion)|fell|drop(?:s|ped)?|declined?|lower(?:ed)?)\b|降低|下降|降至|减至|降到|减小|减弱|减少|下跌|低于|更低",
    "上升": r"\b(?:increas(?:e[ds]?|ing)|rose|rise|higher|greater|elevated)\b|升高|上升|增幅|增大|增加|升至|增至|高于|更高|更大",
    "显著性": r"\b(?:significan(?:t|tly|ce)|non[- ]?significant|insignificant)\b|显著|统计学意义",
    "等效": r"\bequivalen(?:t|ce)\b|等效|等价",
    "非劣": r"\bnon[- ]?inferior(?:ity)?\b|非劣",
    "置信区间": r"\b(?:CIs?|confidence intervals?)\b|置信区间|可信限",
    "标准差": r"\b(?:SD|standard deviations?)\b|标准差",
    "标准误": r"\b(?:SE|SEM|standard errors?)\b|标准误",
    "中位数": r"\bmedian\b|中位数|中位值",
    "均值": r"\b(?:mean|average)\b|均值|平均",
    "配对": r"\bpaired\b|配对",
    "调整": r"\b(?:adjusted|adjustment|corrected for)\b|调整后|经调整|校正后|经校正",
    "上界": r"\b(?:upper bound|bounded above)\b|上界",
    "下界": r"\b(?:lower bound|bounded below)\b|下界",
    "百分或百分点": r"\bpercentage points?\b|百分点",
}
BOUNDS = re.compile(r"\b(?:no|not) (?:less|more) than\b|不低于|不少于|不高于|不超过", re.I)
NAMED = re.compile(r"(?:(?i:\b(?:sample|specimen|group|probe|channel|in))\s+|样品|试样|探头|通道|在)\s*([A-Z]\d*)(?![A-Za-z0-9])")
PAIR = re.compile(r"(?<![A-Za-z0-9])([A-Z]\d*)\s*(?:and|与|和|及|、)\s*([A-Z]\d*)(?![A-Za-z0-9])")
PATTERNS = {k: re.compile(v, re.I) for k, v in CUES.items()}


def compare(src, dst):
    left, right = facts(src), facts(dst)
    alerts = []
    for key in dict.fromkeys([*left, *right]):
        a, b = left.get(key, []), right.get(key, [])
        if Counter(a) != Counter(b):
            alerts.append((key, a, b))
        elif a != b:
            # Reordering unlike dimensions (e.g. "at 5 Hz") is ordinary.
            if key == "数值与单位":
                def group(values):
                    by_unit = {}
                    for x in values:
                        unit = re.sub(r"^[≤≥=≠<>≈~±+\-–]*" + NUM + EXP, "", x)
                        by_unit.setdefault(unit, []).append(x)
                    return by_unit
                if group(a) == group(b) and not re.search(r"respectively|分别|依次", src, re.I):
                    continue
            alerts.append((key + "顺序", a, b))
    for key, rx in PATTERNS.items():
        if key in ("否定", "上升", "下降"):
            a, b = (rx.search(BOUNDS.sub("", text)) for text in (src, dst))
        else:
            a, b = rx.search(src), rx.search(dst)
        if bool(a) != bool(b):
            alerts.append(("回读·" + key, [a[0]] if a else [], [b[0]] if b else []))
    if re.search(r"\bstatistically\b|统计(?:学)?(?:上|意义|显著)", src, re.I) and not re.search(
            r"\bstatistic(?:al|ally)?\b|统计", dst, re.I):
        alerts.append(("回读·统计限定", ["统计"], []))
    def directions(s):
        found = sorted((m.start(), key) for key in ("上升", "下降")
                       for m in PATTERNS[key].finditer(BOUNDS.sub("", s)))
        return [key for _, key in found]
    u, v = directions(src), directions(dst)
    if len(set(u)) > 1 and Counter(u) == Counter(v) and u != v:
        alerts.append(("回读·相反方向的对应", u, v))
    u, v = NAMED.findall(src), NAMED.findall(dst)
    if u and v and len(u) == len(v) and u != v:
        alerts.append(("回读·对象编号", u, v))
    if PATTERNS["顺序对应"].search(src):
        u, v = PAIR.search(src), PAIR.search(dst)
        if u and v and u.groups() != v.groups():
            alerts.append(("回读·分别对应的对象", list(u.groups()), list(v.groups())))
    change = (r"(?:\b(?:increased|decreased|fell|rose|dropped|declined|reduced|lowered)"
              r"(?:\s+(?!(?:by|to|from|at|in|for|and|but)\b)[A-Za-z-]+){0,4}|\bnot)")
    def extent(s):
        by = change + r"\s+by\b|下降了|降低了|减少了|增加了|上升了|[增降]幅"
        to = change + r"\s+to\b|降至|升至|增至|减至|降到|升到"
        return ["变化量" if m[1] else "终值" for m in re.finditer(f"({by})|({to})", s, re.I)]
    u, v = extent(src), extent(dst)
    if u and v and len(u) == len(v) and u != v:
        alerts.append(("回读·变化量或终值", u, v))
    if "|" in src and "|" in dst:
        cells = lambda s: [x.strip() for x in s.strip().strip("|").split("|")]
        a, b = cells(src), cells(dst)
        if len(a) != len(b):
            alerts.append(("表格列数", [str(len(a))], [str(len(b))]))
        elif re.fullmatch(r"[A-Z]\d*", a[0]) and a[0] != b[0]:
            alerts.append(("表格行标", a[:1], b[:1]))
    return alerts
