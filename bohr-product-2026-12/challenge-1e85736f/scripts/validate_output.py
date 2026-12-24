#!/usr/bin/env python3
"""validate_output.py — 校验 lit_track.py 生成的 result.json（结构 + 计数 + 证据一致性）。

用法：
  python -B scripts/validate_output.py --result result.json --input case.json [--strict]

退出码：0 有效；1 无效；2 无法读取输入。
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

STATUSES = ("answered", "partial", "insufficient_evidence", "input_error")
KINDS = ("new_finding", "version_update", "retraction", "correction")
ROLES = ("published", "preprint", "revision", "other", "erratum", "retraction", "correction")
SUPPRESS_REASONS = (
    "window_missing", "seen_before", "duplicate_record", "duplicate_in_chain",
    "same_chain_version",
    "not_in_window", "late_indexed_old", "after_window", "missing_date",
    "date_precision_insufficient", "not_relevant", "source_access_limited",
    "alert_limit", "version_update_disabled", "retraction_disabled",
    "correction_disabled", "superseded_by_retraction", "superseded_by_correction",
    "query_missing", "no_records",
)
TOP_KEYS = ("case_id", "status", "result", "claims", "uncertainties", "sources",
            "change_records", "summary", "gaps", "warnings", "errors", "window",
            "subscription", "counts", "output_contract_fields", "output_contract_unbound",
            "output_contract_shape", "generated_by")
RESULT_KEYS = ("subscription", "window", "queries", "coverage", "new_findings",
               "version_updates", "retractions", "corrections", "notifications",
               "suppressed", "duplicates", "late_indexed_old", "missing_date", "chains",
               "next_snapshot", "counts", "limitations", "evidence")
REQUIRED_NOTIFY = ("alert_id", "kind", "chain_id", "dedupe_key", "title", "record_ids",
                   "reason", "evidence", "delivery", "date")
REQUIRED_ITEM = ("chain_id", "key", "kind", "title", "record_ids", "version_role",
                 "date", "source", "evidence")


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def _try_import_tool():
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import lit_track  # noqa
        return lit_track
    except Exception:
        return None


def validate_result(result, case=None, input_dir=None, strict=False):
    errors = []
    warnings = []
    n = [0]

    def chk(cond, msg, warn=False):
        n[0] += 1
        if not cond:
            (warnings if warn else errors).append(msg)
        return bool(cond)

    if not isinstance(result, dict):
        return {"valid": False, "case_id": None, "checks": 1,
                "errors": ["result.json 顶层必须是对象（dict）"], "warnings": []}

    # ---- 顶层结构 ----
    for k in TOP_KEYS:
        chk(k in result, f"缺少顶层字段：{k}")
    status = result.get("status")
    chk(status in STATUSES, f"status 非法：{status!r}（允许 {STATUSES}）")
    res = result.get("result")
    chk(isinstance(res, dict), "result 必须是对象")
    result_data = res if isinstance(res, dict) else {}
    if isinstance(res, dict):
        for k in RESULT_KEYS:
            chk(k in res, f"result 缺少字段：{k}")
    case_id = result.get("case_id")
    contract_fields = result.get("output_contract_fields")
    unbound = result.get("output_contract_unbound")
    chk(isinstance(contract_fields, list), "output_contract_fields 必须是列表")
    chk(isinstance(unbound, list), "output_contract_unbound 必须是列表")
    if not isinstance(contract_fields, list):
        contract_fields = []
    if not isinstance(unbound, list):
        unbound = []
    chk(set(unbound) <= set(contract_fields), "output_contract_unbound 必须是 output_contract_fields 的子集")
    chk(not (unbound and status == "answered"),
        "存在未绑定契约字段时 status 不得为 answered")

    # ---- 输入交叉核对 ----
    tool = _try_import_tool()
    if case is not None:
        if isinstance(case, dict):
            input_cid = None
            if tool is not None:
                input_cid = tool.case_id_of(case)
            else:
                for k in ("case_id", "caseId", "task_id", "id"):
                    if case.get(k):
                        input_cid = str(case[k])
                        break
            if status != "input_error":
                chk(case_id == input_cid, f"case_id 与输入不一致：{case_id!r} != {input_cid!r}")
            else:
                chk(case_id is None or case_id == input_cid,
                    "input_error 结果的 case_id 应为 null 或与输入一致")
            if tool is not None:
                try:
                    cinfo = tool.extract_contract(case)
                    if cinfo["shape"] != "none":
                        missing = [f for f in cinfo["fields"] if f not in contract_fields]
                        extra = [f for f in contract_fields if f not in cinfo["fields"]]
                        chk(not missing, "结果缺少输入契约字段：" + ", ".join(missing))
                        if extra:
                            chk(False, "结果包含输入契约未列出的字段：" + ", ".join(extra), warn=True)
                except Exception:
                    pass
    # 契约字段出现在顶层；null 的必须在 unbound 内
    for f in contract_fields:
        if f not in result:
            chk(False, f"契约字段未出现在顶层：{f}")
        elif result.get(f) is None and f not in unbound:
            chk(False, f"契约字段值为 null 但未列入 output_contract_unbound：{f}")

    # ---- claims / uncertainties / sources / change_records ----
    claims = result.get("claims")
    chk(isinstance(claims, list) and len(claims) >= 1 or status == "input_error",
        "claims 应为非空列表（input_error 可为空）")
    if isinstance(claims, list):
        for i, c in enumerate(claims):
            chk(isinstance(c, dict), f"claims[{i}] 必须是对象")
            if isinstance(c, dict):
                for k in ("claim_id", "claim", "value", "evidence", "status"):
                    chk(k in c, f"claims[{i}] 缺少 {k}")
                chk(isinstance(c.get("evidence"), list) and len(c.get("evidence", [])) >= 1,
                    f"claims[{i}].evidence 不能为空")
    for name in ("uncertainties", "sources", "change_records", "gaps", "warnings", "errors"):
        chk(isinstance(result.get(name), list), f"{name} 必须是列表")
    if isinstance(result.get("uncertainties"), list):
        for i, u in enumerate(result["uncertainties"]):
            chk(isinstance(u, dict) and "code" in u and "message" in u,
                f"uncertainties[{i}] 需含 code/message")
    if isinstance(result.get("gaps"), list):
        for i, g in enumerate(result["gaps"]):
            chk(isinstance(g, dict) and "code" in g and "message" in g,
                f"gaps[{i}] 需含 code/message")
    chk(isinstance(result.get("summary"), str) and result.get("summary").strip() != "",
        "summary 不能为空")
    chk({"platform", "account", "api key", "api_key", "passwd"} & set(
        str(result.get("summary", "")).lower().split()) == set(), "summary 不应含账号凭证/密钥",
        warn=True)

    # ---- counts 与列表一致性 ----
    counts = result.get("counts")
    chk(isinstance(counts, dict), "counts 必须是对象")
    counts = counts if isinstance(counts, dict) else {}
    if isinstance(res, dict):
        chk(res.get("counts") == counts, "result.counts 与顶层 counts 不一致")
        if status != "input_error":
            chk(res.get("window") == result.get("window"), "result.window 与顶层 window 不一致")
            chk(res.get("subscription") == result.get("subscription"),
                "result.subscription 与顶层 subscription 不一致")
    list_map = {
        "new_findings": ("new_findings", result_data.get("new_findings")),
        "version_updates": ("version_updates", result_data.get("version_updates")),
        "retractions": ("retractions", result_data.get("retractions")),
        "corrections": ("corrections", result_data.get("corrections")),
        "notifications": ("notifications", result_data.get("notifications")),
        "suppressed": ("suppressed", result_data.get("suppressed")),
        "duplicate_records": ("duplicates", result_data.get("duplicates")),
        "late_indexed_old": ("late_indexed_old", result_data.get("late_indexed_old")),
        "missing_date": ("missing_date", result_data.get("missing_date")),
        "chains_total": ("chains", result_data.get("chains")),
    }
    for ck, (rk, lst) in list_map.items():
        if isinstance(lst, list):
            chk(counts.get(ck) == len(lst),
                f"counts.{ck}={counts.get(ck)} 与 result.{rk} 长度 {len(lst)} 不一致")
        elif status != "input_error":
            chk(False, f"result.{rk} 必须是列表")
    chains = result_data.get("chains") if isinstance(result_data.get("chains"), list) else []
    chain_records = {}
    all_chain_record_ids = []
    for ch in chains:
        if not isinstance(ch, dict):
            chk(False, "chains 条目必须是对象")
            continue
        cid = ch.get("chain_id")
        chk(bool(cid), "chains 条目缺少 chain_id")
        if cid:
            chk(cid not in chain_records, f"chains 存在重复 chain_id：{cid}")
        for k in ("keys", "strong_keys", "record_ids", "roles", "records"):
            chk(isinstance(ch.get(k), list), f"chain {cid} 的 {k} 必须是列表")
        rids = ch.get("record_ids") if isinstance(ch.get("record_ids"), list) else []
        for rid in rids:
            chk(rid not in all_chain_record_ids, f"记录 {rid} 出现在多个版本链中")
            all_chain_record_ids.append(rid)
        chain_records[cid] = set(rids)
        for role in (ch.get("roles") or []):
            chk(role in ROLES, f"chain {cid} 的 role 非法：{role!r}")
    if counts.get("records_usable") is not None:
        chk(counts.get("records_usable") == len(all_chain_record_ids),
            f"counts.records_usable={counts.get('records_usable')} 与链内记录数 "
            f"{len(all_chain_record_ids)} 不一致")
    if status != "input_error" and counts.get("records_total") is not None:
        usable_n = counts.get("records_usable") or 0
        restr_n = counts.get("records_restricted") or 0
        chk(counts.get("records_total") == usable_n + restr_n,
            f"counts.records_total={counts.get('records_total')} 与 usable({usable_n})+restricted({restr_n}) 不一致")

    # ---- 条目结构 / 链存在性 ----
    def check_items(name, kind):
        items = result_data.get(name)
        if not isinstance(items, list):
            return
        for i, it in enumerate(items):
            chk(isinstance(it, dict), f"{name}[{i}] 必须是对象")
            if not isinstance(it, dict):
                continue
            for k in REQUIRED_ITEM:
                chk(k in it, f"{name}[{i}] 缺少 {k}")
            chk(it.get("kind") == kind, f"{name}[{i}].kind 应为 {kind}")
            cid = it.get("chain_id")
            chk(cid in chain_records, f"{name}[{i}] 的 chain_id 不在 chains 中：{cid!r}")
            rids = it.get("record_ids") if isinstance(it.get("record_ids"), list) else []
            chk(len(rids) >= 1, f"{name}[{i}].record_ids 不能为空")
            for rid in rids:
                chk(rid in chain_records.get(cid, set()),
                    f"{name}[{i}] 的 record_id {rid} 不在链 {cid} 中")
            chk(isinstance(it.get("evidence"), list) and len(it.get("evidence", [])) >= 1,
                f"{name}[{i}].evidence 不能为空")

    check_items("new_findings", "new_finding")
    check_items("version_updates", "version_update")
    check_items("retractions", "retraction")
    check_items("corrections", "correction")

    # ---- 通知 ----
    notifications = result_data.get("notifications") if isinstance(result_data.get("notifications"),
                                                                  list) else []
    alert_ids, dedupe_keys, notified_chains = set(), set(), set()
    for i, nt in enumerate(notifications):
        chk(isinstance(nt, dict), f"notifications[{i}] 必须是对象")
        if not isinstance(nt, dict):
            continue
        for k in REQUIRED_NOTIFY:
            chk(k in nt, f"notifications[{i}] 缺少 {k}")
        chk(nt.get("kind") in KINDS, f"notifications[{i}].kind 非法：{nt.get('kind')!r}")
        aid = nt.get("alert_id")
        chk(aid not in alert_ids, f"alert_id 重复：{aid}")
        alert_ids.add(aid)
        dk = nt.get("dedupe_key")
        chk(dk not in dedupe_keys, f"notifications 存在重复提醒（dedupe_key={dk}）")
        dedupe_keys.add(dk)
        cid = nt.get("chain_id")
        chk(cid in chain_records, f"notifications[{i}] 的 chain_id 不在 chains 中：{cid!r}")
        notified_chains.add(cid)
        rids = nt.get("record_ids") if isinstance(nt.get("record_ids"), list) else []
        chk(len(rids) >= 1, f"notifications[{i}].record_ids 不能为空")
        for rid in rids:
            chk(rid in chain_records.get(cid, set()),
                f"notifications[{i}] 的 record_id {rid} 不在链 {cid} 中")
        chk(isinstance(nt.get("evidence"), list) and len(nt.get("evidence", [])) >= 1,
            f"notifications[{i}].evidence 不能为空")
        deliv = nt.get("delivery")
        chk(isinstance(deliv, dict) and deliv.get("sent") is False,
            f"notifications[{i}].delivery.sent 必须为 false（离线未发送）")
        if isinstance(nt.get("evidence"), list):
            for ev in nt["evidence"]:
                chk(isinstance(ev, dict) and "record_id" in ev and "field" in ev and "quote" in ev,
                    f"notifications[{i}].evidence 条目需含 record_id/field/quote")

    # 提醒上限
    coverage = result_data.get("coverage") if isinstance(result_data.get("coverage"), dict) else {}
    rules = coverage.get("rules") if isinstance(coverage.get("rules"), dict) else {}
    limit = rules.get("max_per_window")
    if isinstance(limit, int):
        chk(len(notifications) <= limit,
            f"提醒数量 {len(notifications)} 超过 max_per_window={limit}")

    # 同链同 kind 只能有一条通知
    kind_pairs = set()
    for nt in notifications:
        if not isinstance(nt, dict):
            continue
        kp = (nt.get("kind"), nt.get("chain_id"))
        chk(kp not in kind_pairs, f"同链同类型提醒重复：{kp}")
        kind_pairs.add(kp)

    # ---- suppressed ----
    suppressed = result_data.get("suppressed") if isinstance(result_data.get("suppressed"), list) else []
    sup_pairs = set()
    for i, sp in enumerate(suppressed):
        chk(isinstance(sp, dict), f"suppressed[{i}] 必须是对象")
        if not isinstance(sp, dict):
            continue
        for k in ("reason", "chain_id", "record_ids", "details"):
            chk(k in sp, f"suppressed[{i}] 缺少 {k}")
        chk(sp.get("reason") in SUPPRESS_REASONS,
            f"suppressed[{i}].reason 非法：{sp.get('reason')!r}")
        cid = sp.get("chain_id")
        chk(cid in chain_records, f"suppressed[{i}] 的 chain_id 不在 chains 中：{cid!r}")
        pair = (sp.get("reason"), cid)
        chk(pair not in sup_pairs, f"suppressed 重复条目：{pair}")
        sup_pairs.add(pair)

    # 重复记录不应出现在通知的主记录中（同一记录）
    notif_record_ids = set()
    for nt in notifications:
        if isinstance(nt, dict) and isinstance(nt.get("record_ids"), list):
            notif_record_ids.update(nt["record_ids"])
    dup_records = result_data.get("duplicates") if isinstance(result_data.get("duplicates"), list) else []
    for i, d in enumerate(dup_records):
        chk(isinstance(d, dict) and "record_id" in d and "reason" in d,
            f"duplicates[{i}] 需含 record_id/reason")
        if isinstance(d, dict):
            chk(d.get("record_id") not in notif_record_ids,
                f"重复记录 {d.get('record_id')} 不应作为提醒主记录出现")

    # ---- 窗口 ----
    win = result_data.get("window") if isinstance(result_data.get("window"), dict) else {}
    if status != "input_error":
        chk(isinstance(result.get("window"), dict), "顶层 window 必须是对象")
    def parse_iso(v):
        if not v:
            return None
        try:
            s = str(v).replace("Z", "+00:00")
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except Exception:
            return None
    s_dt, u_dt = parse_iso(win.get("since")), parse_iso(win.get("until"))
    if s_dt is not None and u_dt is not None:
        chk(s_dt < u_dt, "window.since 必须早于 window.until")
    if win.get("since") is not None:
        chk(s_dt is not None, "window.since 不是合法 ISO 时间")
    if win.get("until") is not None:
        chk(u_dt is not None, "window.until 不是合法 ISO 时间")
    if status == "answered":
        chk(win.get("present") is True and win.get("complete") is True,
            "answered 状态要求 window.present/complete 为 true")
        chk(len(result.get("gaps") or []) == 0, "answered 状态不得有 gaps")
        chk(len(unbound) == 0, "answered 状态不得有未绑定契约字段")
        chk((counts.get("records_usable") or 0) > 0, "answered 状态要求存在可用记录")
        chk((counts.get("records_total") or 0) > 0, "answered 状态要求存在输入记录")
    if status == "insufficient_evidence":
        chk((counts.get("records_usable") or 0) == 0,
            "insufficient_evidence 状态要求可用记录数为 0")
    if status == "input_error":
        chk(isinstance(result.get("errors"), list) and len(result.get("errors")) >= 1,
            "input_error 状态必须在 errors 中给出原因")

    # ---- 证据包 ----
    ev = result_data.get("evidence")
    if status != "input_error":
        chk(isinstance(ev, dict) and ev.get("type") == "claim_evidence_bundle",
            "result.evidence 应为 claim_evidence_bundle 对象")
        if isinstance(ev, dict) and isinstance(claims, list):
            ec = ev.get("claims") if isinstance(ev.get("claims"), list) else []
            chk(len(ec) == len(claims), "result.evidence.claims 与顶层 claims 数量不一致")
            chk([c.get("claim_id") for c in ec if isinstance(c, dict)] ==
                [c.get("claim_id") for c in claims if isinstance(c, dict)],
                "result.evidence.claims 与顶层 claims 的 claim_id 顺序不一致")

    # ---- 快照 ----
    ns = result_data.get("next_snapshot")
    if status != "input_error":
        chk(isinstance(ns, dict), "next_snapshot 必须是对象")
    if isinstance(ns, dict) and status != "input_error":
        chk(isinstance(ns.get("entries"), list) and len(ns.get("entries", [])) >= 0,
            "next_snapshot.entries 必须是列表")
        if isinstance(ns.get("entries"), list) and "chain_count" in ns:
            chk(ns.get("chain_count") == len(ns["entries"]),
                f"next_snapshot.chain_count={ns.get('chain_count')} 与 entries 长度 {len(ns['entries'])} 不一致")
        chk(isinstance(ns.get("all_keys"), list), "next_snapshot.all_keys 必须是列表")
        chk(isinstance(ns.get("record_ids"), list), "next_snapshot.record_ids 必须是列表")

    if strict:
        errors = errors + warnings
        warnings = []
    return {"valid": len(errors) == 0, "case_id": case_id, "checks": n[0],
            "errors": errors, "warnings": warnings}


def main(argv=None):
    p = argparse.ArgumentParser(description="校验 lit_track result.json")
    p.add_argument("--result", required=True)
    p.add_argument("--input", default=None)
    p.add_argument("--input-dir", default=None)
    p.add_argument("--strict", action="store_true")
    args = p.parse_args(argv)
    try:
        result = load_json(args.result)
    except Exception as e:
        print(json.dumps({"valid": False, "errors": [f"无法读取 result.json：{e}"],
                          "warnings": []}, ensure_ascii=False, indent=2))
        return 1
    case = None
    if args.input:
        try:
            case = load_json(args.input)
        except Exception as e:
            print(json.dumps({"valid": False, "errors": [f"无法读取输入：{e}"],
                              "warnings": []}, ensure_ascii=False, indent=2))
            return 2
    report = validate_result(result, case=case, input_dir=args.input_dir, strict=args.strict)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("valid") else 1


if __name__ == "__main__":
    sys.exit(main())
