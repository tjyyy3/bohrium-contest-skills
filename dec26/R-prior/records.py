# records.py
"""原文证据保全与复核工具。load(path)->dict；records(data)->list[dict] 规范化记录；verify(rows,quotes)->dict 校验结果。
契约：输入 {"records":[{"id","source","locator","text","study"?}]}；仅只读，不联网。用法: check INPUT.json | find INPUT.json QUERY | quote INPUT.json QUOTES.json"""
import json
import sys


class ContractError(ValueError):
    pass


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def unique(pairs):
    obj = {}
    for k,v in pairs:
        if k in obj:
            raise ContractError(f"duplicate key {k}")
        obj[k] = v
    return obj


def invalid(number):
    raise ContractError(f"nonfinite number: {number}")


def load(path):
    with open(path, "r", encoding="utf-8") as fh:
        try:
            data = json.load(fh, object_pairs_hook=unique, parse_constant=invalid)
        except json.JSONDecodeError as exc:
            raise ContractError(f"invalid JSON: {exc}")
    return data


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _valid_id(v):
    if isinstance(v, str):
        return bool(v.strip())
    return _is_int(v)


def records(data):
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise ContractError("top-level records array required")
    rows = []
    for i, item in enumerate(data["records"]):
        if not isinstance(item, dict):
            raise ContractError(f"record {i} not object")
        rid = item.get("id")
        if not _valid_id(rid):
            raise ContractError(f"record {i} invalid id (str nonempty or int)")
        for key in ("source", "locator", "text"):
            if not isinstance(item.get(key), str) or (key != "text" and not item[key].strip()):
                raise ContractError(f"record {i} {key} must be string")
        study = item.get("study")
        if study is not None and not isinstance(study, str):
            raise ContractError(f"record {i} study must be string when present")
        row = {
            "id": rid,
            "source": item["source"],
            "locator": item["locator"],
            "text": item["text"],
        }
        if study is not None:
            row["study"] = study
        rows.append(row)
    return rows


def _id_key(rid):
    # (type-tag, value) keeps 1 and "1" strictly distinct.
    return ("i", rid) if _is_int(rid) else ("s", rid)


def _find_idkey(rows):
    index = {}
    dup = []
    for row in rows:
        k = _id_key(row["id"])
        if k in index:
            dup.append(row["id"])
        else:
            index[k] = row
    return index, dup


def _id_display(rid):
    return json.dumps(rid, ensure_ascii=False)


def _normalize(s):
    return "".join(s.split()).casefold()


def verify(rows, quotes):
    index, dup = _find_idkey(rows)
    exact_groups = {}
    for row in rows:
        if row["text"].strip():
            exact_groups.setdefault(row["text"], []).append(row["id"])
    material_groups = {}
    for row in rows:
        if row.get("study", "").strip():
            material_groups.setdefault(row["study"], []).append(row["id"])

    seen_q = set()
    q_results = []
    dup_quotes = []
    for sq in quotes:
        qline = {"id": sq.get("id") if isinstance(sq, dict) else None}
        q_results.append(qline)
        if not isinstance(sq, dict):
            qline.update(ok=False, reason="malformed quote entry")
            continue
        qid = sq.get("id")
        if not isinstance(qid, str) or not qid.strip():
            qline.update(ok=False, reason="quote id must be nonempty string")
            continue
        if qid in seen_q:
            dup_quotes.append(qid)
            qline.update(ok=False, reason="duplicate quote id")
            continue
        seen_q.add(qid)
        rid = sq.get("record")
        if not _valid_id(rid):
            qline.update(ok=False, reason="record id invalid or wrong type")
            continue
        target = index.get(_id_key(rid))
        if target is None:
            qline.update(ok=False, reason="record id not found (mismatch)")
            continue
        quote = sq.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            qline.update(ok=False, reason="quote must be nonempty string")
            continue
        text = target["text"]
        expected = sq.get("start")
        if expected is None:
            pos0 = text.find(quote)
            if pos0 < 0 or text.find(quote, pos0 + 1) >= 0:
                qline.update(ok=False, reason="exact quote not found" if text.count(quote) == 0 else "ambiguous occurrence")
                continue
            pos = text.find(quote)
        else:
            if not _is_int(expected) or expected < 0 or expected > len(text):
                qline.update(ok=False, reason="start must be nonnegative int within text length")
                continue
            if not text.startswith(quote, expected):
                qline.update(ok=False, reason="exact quote mismatch at start")
                continue
            pos = expected
        qline.update(ok=True, start=pos, end=pos + len(quote))

    return {
        "duplicate_ids": sorted(dup, key=_id_display),
        "empty_text_ids": sorted([r["id"] for r in rows if not r["text"].strip()], key=str),
        "exact_duplicate_groups": sorted([sorted(g, key=str) for g in exact_groups.values() if len(g) > 1], key=str),
        "study_groups": {k: sorted(v, key=str) for k, v in sorted(material_groups.items())},
        "quotes": q_results,
        "duplicate_quotes": sorted(set(dup_quotes)),
    }


def _search(rows, query):
    needle = _normalize(query)
    if not needle:
        raise ContractError("empty search term")
    _, duplicates = _find_idkey(rows)
    if duplicates:
        raise ContractError("ambiguous record IDs")
    out = []
    for row in rows:
        text = row["text"]
        raw = text.find(query)
        if raw >= 0:
            left, right, exact = raw, raw + len(query), True
        else:
            chars, offsets = [], []
            for i, c in enumerate(text):
                if not c.isspace():
                    chars.extend(c.casefold())
                    offsets.extend([i] * len(c.casefold()))
            offset = "".join(chars).find(needle)
            if offset < 0:
                continue
            left, right, exact = offsets[offset], offsets[offset + len(needle) - 1] + 1, False
        out.append(dict(record=row["id"], source=row["source"], locator=row["locator"],
                        kind="exact" if exact else "approx", exact=exact,
                        start=left, end=right, snippet=text[left:right]))
    return sorted(out, key=lambda item: not item["exact"])


def _cmd_check(path):
    data = load(path)
    rows = records(data)
    result = verify(rows, [])
    print(_dumps({
        "record_count": len(rows),
        "duplicate_ids": result["duplicate_ids"],
        "empty_text_ids": result["empty_text_ids"],
        "exact_duplicate_groups": result["exact_duplicate_groups"],
        "study_groups": result["study_groups"],
        "ok": not result["duplicate_ids"] and not result["empty_text_ids"],
    }))
    return 1 if (result["duplicate_ids"] or result["empty_text_ids"]) else 0


def _cmd_find(path, query):
    data = load(path)
    rows = records(data)
    hits = _search(rows, query)
    exact = any(h["kind"] == "exact" for h in hits)
    print(_dumps({"query": query, "has_exact": exact, "hits": hits}))
    return 0


def _cmd_quote(path, quotes_path):
    data = load(path)
    rows = records(data)
    qdata = load(quotes_path)
    if not isinstance(qdata, dict) or not isinstance(qdata.get("quotes"), list):
        raise ContractError("quotes file requires quotes array")
    result = verify(rows, qdata["quotes"])
    failed = [q for q in result["quotes"] if not q.get("ok")] or result["duplicate_quotes"] or result["duplicate_ids"]
    print(_dumps(result))
    return 1 if failed else 0


def main(argv):
    if len(argv) < 3:
        print("usage: records.py check INPUT | find INPUT QUERY | quote INPUT QUOTES", file=sys.stderr)
        return 2
    cmd = argv[1]
    try:
        if cmd == "check" and len(argv) == 3:
            return _cmd_check(argv[2])
        if cmd == "find" and len(argv) == 4:
            return _cmd_find(argv[2], argv[3])
        if cmd == "quote" and len(argv) == 4:
            return _cmd_quote(argv[2], argv[3])
        print("invalid command or arguments", file=sys.stderr)
        return 2
    except (ContractError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
