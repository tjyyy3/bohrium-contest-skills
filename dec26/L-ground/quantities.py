"""A small, inspectable unit system for recall and literal-quantity audit."""
import re
import unicodedata
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache


UNITS = {}


def register(dimension, factor, names):
    for name in names.split():
        UNITS[name] = (dimension, Fraction(str(factor)))


register("time", "0.000000001", "ns 纳秒")
register("time", "0.000001", "μs us 微秒")
register("time", "0.001", "ms msec 毫秒")
register("time", 1, "s sec second seconds 秒 秒钟")
register("time", 60, "min mins minute minutes 分钟")
register("time", 3600, "h hr hrs hour hours 小时 时")
register("time", 86400, "d day days 天 日")
register("time", 604800, "wk week weeks 周")
register("mass", 1000, "kg 千克 公斤")
register("mass", 1, "g 克")
register("mass", ".001", "mg milligram milligrams 毫克")
register("mass", ".000001", "μg ug mcg microgram micrograms 微克")
register("mass", ".000000001", "ng 纳克")
register("mass", "1e-12", "pg 皮克")
register("volume", 1, "L l liter litre liters litres 升")
register("volume", ".001", "mL ml millilitre milliliter millilitres milliliters 毫升")
register("volume", ".000001", "μL uL μl ul 微升")
register("volume", ".000000001", "nL nl 纳升")
register("amount", 1, "mol 摩尔")
register("amount", ".001", "mmol 毫摩尔")
register("amount", ".000001", "μmol umol 微摩尔")
register("amount", ".000000001", "nmol 纳摩尔")
register("length", 1, "m meter meters 米")
register("length", "1000", "km 千米 公里")
register("length", ".01", "cm 厘米")
register("length", ".001", "mm 毫米")
register("length", ".000001", "μm um 微米")
register("length", ".000000001", "nm 纳米")
register("molar", 1, "M")
register("molar", ".001", "mM")
register("molar", ".000001", "μM uM")
register("molar", ".000000001", "nM")
register("molar", "1e-12", "pM")
register("temperature", 1, "°C °c 摄氏度 K")
register("share", ".01", "% percent")
register("share", ".001", "‰")
register("percentage_point", 1, "百分点 pp")
register("fold", 1, "倍 fold")
register("frequency", 1, "Hz 赫兹")
register("frequency", 1000, "kHz 千赫兹")
register("frequency", 1000000, "MHz 兆赫兹")
register("pressure", 1, "Pa 帕")
register("pressure", 1000, "kPa 千帕")
register("pressure", 1000000, "MPa 兆帕")
register("pressure", 100000, "bar")
register("speed_rpm", 1, "rpm")
register("energy", 1, "J 焦耳")
register("energy", 1000, "kJ 千焦")
register("voltage", 1, "V 伏")
register("voltage", ".001", "mV 毫伏")


def options(words):
    return "(?:" + "|".join(map(re.escape, sorted(words, key=lambda w: (-len(w), w)))) + ")"


UNIT = options(UNITS)
END = r"(?![A-Za-zμ0-9])"
SIMPLE = re.compile(UNIT + END)
PER = re.compile(r"(" + UNIT + r")\s*(?:/|每|per)\s*(" + UNIT + r")" + END)
INVERSE = re.compile(r"(" + UNIT + r")[·*.\s]+(" + UNIT + r")\s*\^?-\s*1(?!\d)")
SECOND = re.compile(r"(?:\s*(?:/|per)\s*(" + UNIT + r")"+END+r"|[·*.\s]+("+UNIT+r")\s*\^?-\s*1(?!\d))")
PER_CN = re.compile(r"每(" + UNIT + r")(" + UNIT + r")")
POWER = re.compile(r"(" + UNIT + r")\^?([23])"+END)
HEADER = re.compile(r"(?:^|[\s_(\[/（])(" + UNIT + r"(?:\s*/\s*" + UNIT + r"|\s*[·\s]\s*" + UNIT +
                    r"\s*\^?-1)?)\s*[\])）]?$")
NUM = r"[+\-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d+|\s*[×*x]\s*10\^?[+\-]?\d+)?"
HAN = "零〇一二两三四五六七八九十百千万点"
SMALL = {s: str(i) for i, s in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
NUMBER = re.compile(r"(?P<rel><=|>=|[<>≈~±=]|至少|不低于|不超过|至多|不高于|高于|大于等于|小于等于|大于|低于|小于|约为?|"
                    r"(?i:\bat least\b|\bat most\b|\bmore than\b|\bless than\b|\babout\b|\bapproximately\b))?"
                    r"\s*(?P<number>" + NUM + "|[" + HAN + r"]+|(?i:\b"+options(SMALL)+r"\b))")
REL = {"至少": ">=", "不低于": ">=", "不超过": "<=", "至多": "<=", "不高于": "<=", "高于": ">",
       "大于等于": ">=", "小于等于": "<=", "低于": "<", "大于": ">", "小于": "<", "约": "~", "约为": "~",
       "≈": "~", "at least": ">=", "at most": "<=", "more than": ">", "less than": "<", "about": "~",
       "approximately": "~", "=": ""}
DIGITS = dict(zip("零〇一二两三四五六七八九", "001223456789"))


LABEL = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z][A-Za-z0-9]*-?\d[A-Za-z0-9]*(?:[-.]\d+)*|"
                   r"\d{4}-\d{2}-\d{2})(?![A-Za-z0-9])")


def identifiers(text):
    for m in LABEL.finditer(text):
        token = m[0]
        if re.fullmatch(r"(?:x10|[eE]-?\d+)", token) and text[:m.start()].rstrip()[-1:].isdigit():
            continue
        if (re.fullmatch(UNIT + r"(?:-1|2|3)", token) and
                (text[:m.start()].rstrip()[-1:].isdigit() or
                 re.search(UNIT+r"[·*.\s]+$", text[:m.start()]))):
            continue
        yield m


def ambiguous(text):
    for m in re.finditer(r"(?<![A-Za-z0-9])\d+(?:,\d+)+", text):
        if not re.fullmatch(r"[1-9]\d{0,2}(?:,\d{3})+", m[0]):
            return True
    return bool(re.search(r"(?<![\d.A-Za-z])\d{1,3}(?: \d{3})+(?!\d)", text))


def reading(text, decimal):
    if decimal == ",":
        text = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))", "", text)
        return re.sub(r"(?<=\d),(?=\d)", ".", text)
    return text


@lru_cache(maxsize=4096)
def normal(text):
    text = re.sub(r"10([⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)", r"10^\1", text)
    text = re.sub(r"(?<=\d)[\u202f\u2009\u00a0](?=\d{3}\b)", "", text)
    text = unicodedata.normalize("NFKC", text.replace("，", "、"))
    text = (text.replace("−", "-").replace("≤", "<=").replace("≥", ">=")
            .replace("⁄", "/").replace("∼", "~"))
    text = text.replace("⋅", "·").replace("∙", "·")
    text = re.sub(r"\^\{([+\-]?\d+)\}", r"^\1", text)
    text = re.sub(r"(?<!\d)([+\-±])\s+(?=\d)", r"\1", text)
    text = re.sub(r"(?<=\d)-(?="+UNIT+END+")", " ", text)
    for word, replacement in (("不到", "<"), ("不大于", "<="), ("不小于", ">="),
                              ("超过", ">"), ("大约", "~"), ("少于", "<"), ("多于", ">")):
        text = re.sub(r"(?<!不)"+word+r"(?=\s*[.\d"+HAN+"])", replacement, text)
    text = re.sub(r"(?<![\d.])10\^([+\-]?\d+)",
                  lambda m: m[0] if text[:m.start()].rstrip().endswith(("×", "x", "*")) else "1e"+m[1], text)
    text = re.sub(r"\(("+NUM+r"\s*±\s*"+NUM+r")\)\s*(?="+UNIT+r")", r"\1 ", text)
    text = re.sub(r"每("+UNIT+r")\s*("+NUM+"|["+HAN+r"]+)\s*("+UNIT+r")", r"\2\3/\1", text)
    return re.sub(r"(?<=\d)\s*[–—~\-]\s*(?=\d)", " 至 ", text)


def decimal_text(t):
    if t.lower() in SMALL:
        return SMALL[t.lower()]
    if t[0] not in HAN:
        return re.sub(r"\s*[×*x]\s*10\^?", "e", t.replace(",", ""))
    whole, dot, frac = t.partition("点")
    if all(c in DIGITS for c in whole):
        digits = "".join(DIGITS[c] for c in whole)
    else:
        total = chunk = 0
        last = None
        for s in whole:
            if s in DIGITS:
                last = int(DIGITS[s])
            elif s == "万":
                total += (chunk + (last or 0)) * 10000
                chunk, last = 0, None
            else:
                chunk += (last or 1) * {"十": 10, "百": 100, "千": 1000}[s]
                last = None
        digits = str(total + chunk + (last or 0))
    return (digits or "0") + ("." + "".join(DIGITS[c] for c in frac) if dot else "")


EXTRA = re.compile(r"^(?:\s*[/·^%]|\s+[wv]/[wv])")
UNKNOWN = re.compile(r"[A-Za-zμ°%]+(?:\^?\d+)?(?:\s*[·/^]\s*[-\wμ()·^/]+|\s+[wv]/[wv]|%)*")


def read_unit(rest):
    for regex in (PER, INVERSE, PER_CN):
        match = regex.match(rest)
        if match:
            a, b = match.groups()
            if regex is PER_CN:
                a, b = b, a
            da, fa = UNITS[a]
            db, fb = UNITS[b]
            dim = "molar" if (da, db) == ("amount", "volume") else da+"/"+db
            factor = fa/fb
            end = match.end()
            further = SECOND.match(rest[end:])
            if further:
                dc, fc = UNITS[further[1] or further[2]]
                dim += "/"+dc
                factor /= fc
                end += further.end()
            if not EXTRA.match(rest[end:]):
                return dim, factor, rest[:end]
    inverse = re.match(r"("+UNIT+r")\s*\^?-1(?!\d)", rest)
    if inverse and not EXTRA.match(rest[inverse.end():]):
        d, f = UNITS[inverse[1]]
        return "inverse/"+d, 1/f, inverse[0]
    match = POWER.match(rest)
    if match:
        d, f = UNITS[match[1]]
        if d == "length" and not EXTRA.match(rest[match.end():]):
            return d+"^"+match[2], f**int(match[2]), match[0]
    match = SIMPLE.match(rest)
    if match and not EXTRA.match(rest[match.end():]):
        return *UNITS[match[0]], match[0]
    match = UNKNOWN.match(rest)
    if match and match[0].lower() not in {
        "at", "for", "with", "of", "in", "and", "to", "or", "is", "was", "by", "the", "on",
        "samples", "sample", "days", "from", "under", "than", "participants", "when", "a", "phase",
        "measurements", "times", "trials", "versus", "vs", "as", "patients", "animals", "runs"
    }:
        return "literal:"+match[0], Fraction(1), match[0]
    return "number", Fraction(1), ""


@lru_cache(maxsize=4096)
def pure_number(text):
    m = NUMBER.fullmatch(normal(text).strip())
    return bool(m and m["number"] not in ("点",))


@lru_cache(maxsize=4096)
def unit_only(text):
    s = normal(text).strip()
    dim, _, name = read_unit(s)
    return bool(name == s and name and not dim.startswith("literal:"))


def numeric_term(text):
    s = normal(text).strip()
    m = NUMBER.match(s)
    if not m:
        return False
    tail = s[m.end():].strip()
    return not tail or unit_only(tail)


@lru_cache(maxsize=2048)
def quantities(text, default=""):
    """(shown input, dimension, exact base value, qualifier, unit)."""
    if ambiguous(text):
        return ()
    labels = list(identifiers(text))
    for label in reversed(labels):
        text = text[:label.start()] + " " + text[label.end():]
    s = normal(text)
    out = []
    stop = 0
    trailing_rel = ""
    for match in NUMBER.finditer(s):
        raw = match["number"]
        a, b = match.span("number")
        if a < stop:
            continue
        if raw[0] in HAN and raw.endswith("点"):
            continue
        rel = (match["rel"] or "").lower()
        rel = REL.get(rel, rel) or trailing_rel
        trailing_rel = ""
        rest = s[b:].lstrip()
        dim, factor, name = read_unit(rest)
        percent = s[:a].endswith("百分之")
        if percent:
            dim, factor, name = "share", Fraction(1, 100), "%"
        if not name and (m := re.match(r"(至|到|±)\s*("+NUM+r")\s*", rest)):
            dim, factor, name = read_unit(rest[m.end():])
            if m[1] != "±" and not rel:
                rel = "range-start:"
                trailing_rel = "range-end:"
        if not name and default:
            dim, factor, name = read_unit(normal(default))
        if raw[0] in HAN or raw.lower() in SMALL:
            if (not name or dim.startswith("literal:")) and not default:
                continue
        if not percent and name and rest.startswith(name):
            stop = b + len(s[b:])-len(rest) + len(name)
            suffix = s[stop:].lstrip()
            if not rel and suffix.startswith(("以上", "以下")):
                rel = ">=" if suffix.startswith("以上") else "<="
        try:
            number = Decimal(decimal_text(raw))
        except KeyError:
            continue
        if abs(number.adjusted()) > 500 or len(raw) > 1000:
            raise ValueError("numeric exponent or length outside supported range")
        val = Fraction(number) * factor
        if name in ("°C", "°c", "摄氏度") and rel != "±":
            val += Fraction(27315, 100)
        out.append((rel+raw+name, dim, str(val), rel, name))
    return tuple(out)


@lru_cache(maxsize=4096)
def cell_values(key, value, paired):
    hint = HEADER.search(normal(key))
    label = paired or (hint[1] if hint else "")
    measured = label and (pure_number(value) or
                          re.fullmatch(NUM+r"\s*(?:至|到|±)\s*"+NUM, normal(value).strip()))
    return quantities(value, label if measured else "")


def part_values(p):
    return cell_values(p.get("key", ""), reading(p["text"], p.get("decimal")), p.get("unit_text"))


def paired_parts(parts, pair):
    i, j = pair
    p, u = parts[i-1], parts[j-1]
    if (i == j or not pure_number(p["text"]) or not unit_only(u["text"])
            or any(v[1] != "number" for v in part_values(p))):
        raise ValueError("pair requires a plain number and a known unit in distinct fields of that record")
    result = list(parts)
    result[i-1] = dict(p, unit_text=u["text"].strip(), unit_at=u["at"])
    return result


def proposals(block):
    parts = block["parts"]
    if block["kind"] not in {"record", "row"} or len(parts) < 2:
        return
    candidates = [i for i, p in enumerate(parts, 1)
                  if pure_number(p["text"]) and not any(v[1] != "number" for v in part_values(p))]
    if not candidates:
        return
    for j, p in enumerate(parts, 1):
        if unit_only(p["text"]):
            for i in candidates:
                if abs(i-j) == 1 or len(candidates) == 1:
                    combined = paired_parts(parts, [i, j])[i-1]
                    for value in part_values(combined):
                        yield [i, j], value


def values(block, context=False):
    parts = block["parts"] + (block["context"] if context else [])
    return [(v, p["at"]) for p in parts for v in part_values(p)]


def compatible(a, b, strict=True):
    return a[1:3] == b[1:3] and (not strict or a[3] == b[3])
