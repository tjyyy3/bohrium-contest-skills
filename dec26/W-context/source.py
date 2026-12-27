"""Read one case. Keep manuscript coordinates independent from decisions."""
import hashlib
import json
import re
from word import word_blocks


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))


def digest(b):
    return hashlib.sha256(b).hexdigest()


def choose(obj, *names, default=None):
    for key in names:
        if key in obj:
            return obj[key]
    return default


def required(s, label):
    if not isinstance(s, str) or not s.strip():
        raise ValueError(label + " 不能为空")
    return s.strip()


def unique(ids, name):
    if len(set(ids)) != len(ids):
        raise ValueError(name + " 重复")


def records(x):
    if isinstance(x, dict):
        x = [dict(v, id=k) if isinstance(v, dict) else {"id": k, "quote": v} for k, v in x.items()]
    if not isinstance(x, list):
        raise ValueError("候选清单须为数组或 ID 映射")
    result = {}
    for row in x:
        if isinstance(row, str):
            row = {"id": row}
        cid = required(choose(row, "id", "candidate_id", "编号", "候选编号"), "候选 ID")
        if cid in result:
            raise ValueError("候选 ID 重复 " + cid)
        result[cid] = row
    return result


def paragraphs(raw):
    if isinstance(raw, str):
        raw = raw.splitlines()
    if isinstance(raw, dict):
        raw = [{"id": k, "text": v} for k, v in raw.items()]
    if not isinstance(raw, list):
        raise ValueError("缺完整原文。请提供材料路径或段落数组")
    blocks = {}
    for i, row in enumerate(raw, 1):
        if isinstance(row, str):
            row = {"text": row}
        key = str(choose(row, "id", "ref", "段号", default=f"p{i}"))
        text = choose(row, "text", "content", "原文", "正文")
        if not key.strip() or key in blocks or not isinstance(text, str):
            raise ValueError("段号不唯一或正文无效 " + key)
        blocks[key] = text
    marks = {k: {"where": "正文", "yellow": [], "pins": []} for k in blocks}
    return blocks, marks, []


def prepare(path, info):
    originals = [path]
    data = path.read_bytes()
    info["input_sha256"] = digest(data)
    spec = json.loads(data.decode("utf-8-sig"))
    case = required(choose(spec, "case_id", "案例编号", "case", "id"), "案例编号")
    info["case_id"] = case
    missing, common = [], {}
    info["common_sha256"] = {}
    for key in ("common_task", "common_output"):
        if spec.get(key):
            p = path.parent / spec[key]
            if not p.is_file():
                missing.append(key + " 缺件 " + p.name)
                continue
            originals.append(p)
            buf = p.read_bytes()
            info["common_sha256"][key] = digest(buf)
            common[key] = buf.decode("utf-8-sig")
    mat = choose(spec, "material", "docx", "文档")
    if isinstance(mat, str):
        mat = {"path": mat}
    if mat is not None:
        p = path.parent / required(choose(mat, "path", "filename"), "稿件路径")
        info["material"] = p.name
        if mat.get("sha256"):
            info["expected_sha256"] = mat["sha256"]
        if not p.is_file():
            missing.append("原稿缺件 " + p.name)
        else:
            originals.append(p)
            blob = p.read_bytes()
            info["material_sha256"] = digest(blob)
            if mat.get("sha256") and mat["sha256"].lower() != digest(blob):
                missing.append("稿件 SHA-256 不符 " + p.name)
    if missing:
        raise ValueError("；".join(missing) + "。无法核实原始语境、清单和锁定范围，请补齐或核对版本")
    if mat is None:
        blocks, marks, warnings = paragraphs(choose(spec, "paragraphs", "text", "段落", "正文", "manuscript"))
        info["material"] = "内嵌正文"
    elif p.suffix.lower() == ".docx":
        blocks, marks, warnings = word_blocks(blob)
    elif p.suffix.lower() in (".txt", ".md"):
        blocks, marks, warnings = paragraphs(blob.decode("utf-8-sig"))
    else:
        raise ValueError("仅接受 docx 或 UTF-8 文本")
    if not any(s.strip() for s in blocks.values()):
        raise ValueError("空原稿")
    names = ("candidates", "candidate_list", "候选", "候选清单")
    explicit = choose(spec, *names)
    listed = records(explicit) if explicit is not None else {}
    groups = records(choose(spec, "candidate_groups", "分组", default=[]))
    if explicit is not None and groups.keys() - listed.keys():
        raise ValueError("分组与显式候选清单矛盾，请核对 ID")
    for cid, g in groups.items():
        if not isinstance(g.get("members"), list) or not g["members"]:
            raise ValueError(cid + " 缺组员")
        required(g.get("paragraph_anchor"), cid + " 段锚")
        for m in g["members"]:
            required(m, cid + " 组员")
    locked = choose(spec, "locked_ids", "锁定编号", default=[])
    if not isinstance(locked, list):
        raise ValueError("locked_ids 应为须原样保留的候选 ID 数组")
    locked = list(dict.fromkeys(locked + [k for k, v in listed.items() if choose(v, "locked", "锁定") is True]))
    if explicit is not None and set(locked) - listed.keys():
        raise ValueError("须保留 ID 超出清单")
    pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(case) + r"[-‐‑–－]\d+(?![A-Za-z0-9_])")
    hints = {}
    for ref, s in blocks.items():
        for m in pattern.finditer(s):
            hints.setdefault(m.group(), []).append(ref)
    suggested = list(listed) if explicit is not None else list(dict.fromkeys([*hints, *groups]))
    meta = {k: v for k, v in spec.items() if k not in (*names, "paragraphs", "text", "段落", "正文", "manuscript", "material", "docx", "文档")}
    info["snapshot"] = digest(encoded(info).encode("utf-8"))
    return dict(info=info, originals=originals, blocks=blocks, marks=marks, warnings=warnings,
                word=mat is not None and p.suffix.lower() == ".docx",
                listed=listed, explicit=explicit is not None, hints=hints, suggested=suggested,
                groups=groups, locked=locked, common=common, meta=meta)


def describe(src):
    lines = [f"案例 {src['info']['case_id']} | {src['info']['snapshot']}",
             "题设和作者约束（原字段）", encoded(src["meta"])]
    for k, s in src["common"].items():
        lines += [k, s]
    lines += ["外部清单" if src["explicit"] else "仅有文内 ID 提示，须读原稿核实", encoded(src["listed"] or src["hints"]),
              "提取时需复核 " + str(src["warnings"]), "正文与批注（编号按文档顺序，含空段。偏移从 0 起，右端不含）"]
    for ref, text in src["blocks"].items():
        mark = src["marks"][ref]
        lines.append(f"[{ref} {mark['where']} {' '.join(mark['pins'])}] {text}")
        if mark["yellow"]:
            spans = [f"{a}:{b} {text[a:b]}" for a, b in mark["yellow"]]
            lines.append("    黄 " + " | ".join(spans))
    return "\n".join(lines) + "\n"


def offsets(text, quote):
    return [m.start() for m in re.finditer("(?=" + re.escape(quote) + ")", text)]


def locate(src, point):
    if not isinstance(point, list) or len(point) not in (2, 3):
        raise ValueError("定位格式应为 [段号, 原样短引, 可选的第几处]")
    key, quote = point[:2]
    if key not in src["blocks"]:
        raise ValueError("无此段 " + str(key))
    required(quote, "原样短引")
    places = offsets(src["blocks"][key], quote)
    if not places:
        raise ValueError(key + " 短引与原文不符")
    nth = point[2] if len(point) == 3 else 1 if len(places) == 1 else 0
    if type(nth) is not int or not 1 <= nth <= len(places):
        raise ValueError(key + " 重复短引须给正确序位（从 1 起）")
    i = places[nth - 1]
    return {"ref": key, "where": src["marks"][key]["where"], "start": i, "end": i + len(quote), "quote": quote}


def marker_pattern(cid):
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(cid) + r"(?![A-Za-z0-9_])")


def binding(src, cid):
    """Use native ranges or an immediately adjacent label. Never choose by paragraph order."""
    spans = set()
    for ref in src["hints"].get(cid, []):
        mark = src["marks"][ref]
        bounds = mark.get("range", [])
        if len(bounds) == 2 and bounds[0][0] == bounds[1][0]:
            (k, a), (_, b) = bounds
            if a < b:
                spans.add((k, a, b))
        text = src["blocks"][ref]
        for tag in marker_pattern(cid).finditer(text):
            for a, b in mark["yellow"]:
                left = tag.end() <= a and re.fullmatch(r"\s*[\]】〕）)]?\s*", text[tag.end():a])
                right = b <= tag.start() and re.fullmatch(r"\s*[\[【〔（(]?\s*", text[b:tag.start()])
                if left or right:
                    spans.add((ref, a, b))
    if len(spans) == 1:
        return next(iter(spans))
    if spans:
        return False  # Conflicting markers must be resolved from the source.


def as_point(src, key, start, end):
    text = src["blocks"][key]
    quote = text[start:end]
    positions = offsets(text, quote)
    return [key, quote] + ([positions.index(start) + 1] if len(positions) > 1 else [])


def proposal(src, cid):
    group = src["groups"].get(cid)
    hits = src["hints"].get(cid, [])
    if group:
        refs = [k for k, s in src["blocks"].items() if group["paragraph_anchor"] in s and not src["marks"][k]["where"].startswith("批注")]
        if len(refs) == 1:
            return [[refs[0], m] for m in group["members"]]
        return []
    row = src["listed"].get(cid, {})
    ref = choose(row, "ref", "paragraph_id", "paragraph", "段号")
    quote = choose(row, "quote", "text", "span", "anchor", "片段", "原文")
    if isinstance(quote, str) and quote:
        refs = [str(ref)] if ref is not None else [k for k, s in src["blocks"].items() if quote in s]
        if len(refs) == 1:
            return [[refs[0], quote] + ([row["occurrence"]] if "occurrence" in row else [])]
    match = binding(src, cid)
    if match is False:
        return []
    if match:
        return [as_point(src, *match)]
    candidates = [(k, *src["marks"][k]["yellow"][0]) for k in hits if len(src["marks"][k]["yellow"]) == 1]
    return [as_point(src, *candidates[0])] if len(candidates) == 1 else []
