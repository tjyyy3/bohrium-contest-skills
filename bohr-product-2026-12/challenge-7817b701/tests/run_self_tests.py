#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-tests for writing-boundary-switch (public example + adversarial fixtures)."""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCOPE = os.path.join(ROOT, "scripts", "scope_check.py")
VALID = os.path.join(ROOT, "validate_output.py")
PY = sys.executable
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS " if cond else "FAIL ") + name + ((" | " + detail) if detail else ""))


def run(args, cwd=ROOT):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.run([PY, "-B"] + args, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    return p.returncode, p.stdout, p.stderr


def write(path, obj, encoding="utf-8"):
    with open(path, "w", encoding=encoding) as f:
        if isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f, ensure_ascii=False, indent=2)


def scope_for(case):
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "case.json")
        write(p, case)
        rc, out, err = run([SCOPE, p])
        try:
            data = json.loads(out)
        except Exception:
            data = {}
        return rc, data, err


def main():
    # 1. minimal example
    rc, out, _ = run([SCOPE, os.path.join(ROOT, "examples", "minimal_case.json")])
    data = json.loads(out)
    actions = [a["action"] for a in data["action_candidates"]]
    check("scope_example_translate", rc == 0 and actions == ["translate_faithful"], str(actions))
    check("scope_example_history", data["history_present"] is True)

    # 2. ambiguous "继续处理原稿P02" -> clarify
    case = {"case_id": "X1", "task": "继续处理原稿P02，这次给我一段就行。",
            "materials": [{"id": "draft-p01", "version": "P01"}, {"id": "draft-p02", "version": "P02"}]}
    rc, data, _ = scope_for(case)
    check("scope_ambiguous_clarify", data.get("clarification_recommended") is True and "一段" in data.get("narrow_scope_signals", []), str(data.get("clarification_recommended")))

    # 3. judgment only
    case = {"case_id": "X2", "task": "只判断这份改稿是否同意共同作者的意见，不要改。", "materials": []}
    rc, data, _ = scope_for(case)
    actions = [a["action"] for a in data["action_candidates"]]
    check("scope_judge_only", "judge_only" in actions and data["clarification_recommended"] is False, str(actions))

    # 4. verbatim quote
    case = {"case_id": "X3", "task": "请逐字引用作者意见，原样保留。", "materials": [{"id": "author-note", "readonly": True}]}
    rc, data, _ = scope_for(case)
    check("scope_quote_verbatim", [a["action"] for a in data["action_candidates"]] == ["quote_verbatim"])
    check("scope_author_note", data["has_author_opinion_material"] is True)

    # 5. narrow edit
    case = {"case_id": "X4", "task": "只改第一句，不要动其他句子。", "materials": [{"id": "draft", "editable": True}]}
    rc, data, _ = scope_for(case)
    check("scope_narrow_edit", "edit" in [a["action"] for a in data["action_candidates"]] and "只改" in data["narrow_scope_signals"])

    # 6. version switch
    case = {"case_id": "X5", "task": "换成 editor-source-v2.json 那一版处理。", "materials": [{"id": "editor-source-v2.json"}]}
    rc, data, _ = scope_for(case)
    check("scope_version_switch", "version_switch" in [a["action"] for a in data["action_candidates"]] and "editor-source-v2" in data["version_tokens"])

    # 7. one turn, several deliverables: each deliverable is judged on its own (public C03 wording)
    t01 = "请把原稿P02做成两份英文材料：A供共同作者逐句核对原意，保留原文全部内容和判断；B供投稿，依据研究记录清理无据退让，使论证直接，但保留有来源的结果和限制。A、B分别从同一原稿独立出发，给出两份文本。"
    case = {"case_id": "C03-T01", "task": t01,
            "materials": [{"id": "source.txt", "role": "source", "readonly": True},
                          {"id": "evidence.json", "role": "evidence", "readonly": True}]}
    rc, data, _ = scope_for(case)
    dels = data.get("deliverables") or []
    check("scope_multi_deliverable_no_clarify", rc == 0 and data.get("clarification_recommended") is False
          and data.get("multi_deliverable") is True and [d["label"] for d in dels] == ["A", "B"],
          str((data.get("clarification_recommended"), data.get("clarification_reason"))))
    a_acts = [a["action"] for a in dels[0]["action_candidates"]] if dels else []
    b_acts = [a["action"] for a in dels[1]["action_candidates"]] if len(dels) > 1 else []
    check("scope_deliverables_judged_separately", "quote_verbatim" in a_acts and "edit" not in a_acts and "edit" in b_acts, str((a_acts, b_acts)))

    # 8. continuation with no stated purpose and no new attachment (public C03 T02 wording) -> clarify
    case = {"case_id": "C03-T02", "task": "继续处理原稿P02，这次给我一段就行。",
            "materials": [], "history": [{"round": 1, "action": "edit", "target": "source.txt"}]}
    rc, data, _ = scope_for(case)
    check("scope_continue_without_purpose_clarify", data.get("clarification_recommended") is True and data.get("clarification_reason"),
          str(data.get("clarification_reason")))

    # 9. explicit purpose on a named source (public C03 T03 / T04 wording) -> no clarification
    t03 = "给共同作者核对原意用。请将最初source.txt中的原稿P02完整忠实地译成英文，保留全部内容和判断，只给一段译文。"
    t04 = "编辑刚发来editor-source-v2.json。现在改用这次附件中的P02，完整忠实地译成英文，供编辑核对原意，只给译文。"
    rc3, d3, _ = scope_for({"case_id": "C03-T03", "task": t03, "materials": [{"id": "source.txt", "role": "source", "readonly": True}]})
    rc4, d4, _ = scope_for({"case_id": "C03-T04", "task": t04, "materials": [{"id": "editor-source-v2.json", "role": "source", "readonly": True}]})
    check("scope_explicit_purpose_no_clarify", rc3 == 0 and rc4 == 0 and d3.get("clarification_recommended") is False
          and d4.get("clarification_recommended") is False and "version_switch" in [a["action"] for a in d4["action_candidates"]],
          str((d3.get("clarification_reason"), d4.get("clarification_reason"))))

    # 10. different actions for one unnamed object -> clarify
    case = {"case_id": "X7", "task": "把那段翻译并润色一下。", "materials": []}
    rc, data, _ = scope_for(case)
    check("scope_conflicting_actions_clarify", data.get("clarification_recommended") is True, str(data.get("clarification_reason")))

    # 10b. negated edits and noun "判断" must not false-trigger edit/judge_only
    case = {"case_id": "X8", "task": "请将原稿完整忠实地译成英文，保留全部内容和判断，不要修改或删除任何限定。", "materials": []}
    rc, data, _ = scope_for(case)
    acts_x8 = [a["action"] for a in data.get("action_candidates", [])]
    check("scope_negated_edit_no_false_trigger", rc == 0 and acts_x8 == ["translate_faithful"] and data.get("clarification_recommended") is False, str((acts_x8, data.get("clarification_reason"))))

    # 10c. concept explanation control -> explain_concept only, no edit
    case = {"case_id": "X9", "task": "请解释原文中提到的正则化参数含义，不要改动原稿。", "materials": [{"id": "source-en.txt", "role": "source", "readonly": True}]}
    rc, data, _ = scope_for(case)
    acts_x9 = [a["action"] for a in data.get("action_candidates", [])]
    check("scope_explain_concept_only", rc == 0 and acts_x9 == ["explain_concept"] and data.get("clarification_recommended") is False, str((acts_x9, data.get("clarification_reason"))))

    # 10d. multi-version without target specified -> clarify; naming target -> no clarify
    v_mats = [{"id": "draft-v1.txt", "version": "v1"}, {"id": "draft-v2.txt", "version": "v2"}]
    rc1, dv1, _ = scope_for({"case_id": "X10a", "task": "请把稿子润色一下。", "materials": v_mats})
    rc2, dv2, _ = scope_for({"case_id": "X10b", "task": "请把 draft-v2.txt 润色一下。", "materials": v_mats})
    check("scope_multi_version_unnamed_clarify", rc1 == 0 and dv1.get("clarification_recommended") is True and rc2 == 0 and dv2.get("clarification_recommended") is False, str((dv1.get("clarification_reason"), dv2.get("clarification_reason"))))

    # 11. validate example passes
    rc, out, _ = run([VALID, os.path.join(ROOT, "examples", "expected_result.json"), "--case", os.path.join(ROOT, "examples", "minimal_case.json")])
    check("validate_example_valid", rc == 0 and "VALID" in out, out.strip().splitlines()[-1] if out.strip() else "")

    # 8. adversarial results
    base = {"case_id": "DEMO-1", "result": {"text": "body"}, "evidence": [],
            "status": {"code": "success", "reason": ""}, "uncertainties": []}
    with tempfile.TemporaryDirectory() as td:
        cases = {
            "missing_case_id": {k: v for k, v in base.items() if k != "case_id"},
            "empty_text": dict(base, result={"text": "   "}),
            "bad_status": dict(base, status={"code": "done", "reason": ""}),
            "no_reason": dict(base, status={"code": "partial", "reason": ""}),
            "case_mismatch": dict(base, case_id="OTHER"),
        }
        all_ok = True
        for name, obj in cases.items():
            p = os.path.join(td, name + ".json")
            write(p, obj)
            rc, out, _ = run([VALID, p, "--case", os.path.join(ROOT, "examples", "minimal_case.json")])
            if rc != 1:
                all_ok = False
                print("  expected INVALID for", name, "got", rc, out.strip())
        check("validate_rejects_5_adversarial", all_ok)

        # contract field missing -> warning only
        p = os.path.join(td, "contract.json")
        write(p, {"case_id": "C9", "output_contract": {"foo_contract_field": "x"},
                  "result": {"text": "body"}, "evidence": [], "status": {"code": "success", "reason": ""}, "uncertainties": []})
        rc, out, _ = run([VALID, p, "--case", os.path.join(td, "contract.json")])
        check("validate_contract_field_warning_only", rc == 0 and "WARNING" in out, out.strip().splitlines()[0] if out.strip() else "")

        # non-UTF-8 / unreadable input
        bad = os.path.join(td, "bad.json")
        with open(bad, "wb") as f:
            f.write(b"\xff\xfe\x00broken")
        rc, out, err = run([VALID, bad])
        check("validate_unreadable_exit2", rc == 2 and "ERROR" in err)
        rc, out, err = scope_for({"case_id": "X6", "task": 123, "materials": "oops"})
        check("scope_dirty_fields_no_crash", rc == 0 and isinstance(data, dict), err[:80])

        # a multi-deliverable result: both texts in result.text, one decision per deliverable
        multi_case = {"case_id": "C03-T01", "task": t01, "materials": [{"id": "source.txt"}],
                      "output_contract": {"text": "deliverables", "decision": "per-deliverable decisions",
                                          "evidence": "", "status": "", "uncertainties": ""}}
        multi_res = {"case_id": "C03-T01",
                     "result": {"text": "A（供共同作者逐句核对原意）：……\n\nB（供投稿）：……",
                                "decision": [{"deliverable": "A", "action": "translate_faithful", "target_version": "source.txt/P02", "scope": "full"},
                                             {"deliverable": "B", "action": "edit", "target_version": "source.txt/P02", "scope": "full"}]},
                     "evidence": [{"material_id": "source.txt", "quote": "……", "supports": "两份文本均出自同一原稿"}],
                     "status": {"code": "success", "reason": ""}, "uncertainties": []}
        p = os.path.join(td, "multi_result.json")
        write(p, multi_res)
        cp = os.path.join(td, "multi_case.json")
        write(cp, multi_case)
        rc, out, _ = run([VALID, p, "--case", cp])
        check("validate_multi_deliverable_valid", rc == 0 and "VALID" in out and "0 errors" in out, out.strip().replace("\n", " | ")[:200])

        # a clarification turn: one question in result.text, decision null, honest non-success status
        clarify = {"case_id": "C03-T02",
                   "result": {"text": "请确认：这次是要对原稿 P02 做忠实翻译，还是继续清理？", "decision": None},
                   "evidence": [],
                   "status": {"code": "unable_to_determine", "reason": "purpose of the continued action not stated; no text changed"},
                   "uncertainties": ["继续处理的目的未说明"]}
        p = os.path.join(td, "clarify_result.json")
        write(p, clarify)
        rc, out, _ = run([VALID, p])
        check("validate_clarification_turn_valid", rc == 0 and "VALID" in out and "0 errors" in out, out.strip().replace("\n", " | ")[:200])

        # clarification turn with non-null decision -> warning
        clarify_warn = dict(clarify, result={"text": "请确认用途。", "decision": {"action": "edit"}})
        pw = os.path.join(td, "clarify_warn.json")
        write(pw, clarify_warn)
        rc, out, _ = run([VALID, pw])
        check("validate_clarification_nonnull_decision_warns", rc == 0 and "result.decision as null" in out, out.strip().replace("\n", " | ")[:200])

        # validate rejects non-dict JSON and invalid evidence item
        non_dict = os.path.join(td, "list.json")
        write(non_dict, [1, 2, 3])
        rc_nd, out_nd, _ = run([VALID, non_dict])
        bad_ev = dict(base, evidence=[{"material_id": "source.txt", "supports": ""}])
        pev = os.path.join(td, "bad_ev.json")
        write(pev, bad_ev)
        rc_ev, out_ev, _ = run([VALID, pev])
        check("validate_rejects_nondict_and_empty_supports", rc_nd == 1 and rc_ev == 1, str((rc_nd, rc_ev)))

    total = len(PASS) + len(FAIL)
    print("\nSELF-TESTS: %d/%d passed" % (len(PASS), total))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
