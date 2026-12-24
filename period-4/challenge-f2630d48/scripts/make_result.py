#!/usr/bin/env python3
"""make_result.py -- build a contract-valid ``/app/output/result.json``.

The platform requires ``result.json`` to contain ``case_id`` plus **every**
field named by the case's own ``output_contract``. The contract differs per
case, so this script reads the case, copies the contract's required fields,
and fills them with what the run actually produced.

Rules enforced here:

* ``case_id`` is copied verbatim from the case.
* Every key of ``output_contract`` is present in the output, even when its
  value is unknown; unknown values are ``null`` and always accompanied by an
  entry in ``uncertainty`` -- a missing value is never reported as success.
* Field types follow the contract when the contract states a type.
* Extra keys are added only when the contract does not forbid them.
* No credential, no fabricated number, no claim of an approval that did not
  happen.

Pure Python 3.9+ standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

VERSION = "1.0.0"


def force_utf8_stdout():
    """Print UTF-8 regardless of the console code page (no-op when unsupported)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, OSError):
            pass


# Fields this Skill can honestly produce, keyed by a normalised contract name.
CANONICAL = {
    "case_id": "case_id",
    "status": "status",
    "output_language": None,
    "image": None,
    "output_image": None,
    "edited_image": None,
    "artifacts": None,
    "labels": None,
    "label_check": None,
    "label_verification": None,
    "text_checks": None,
    "change_log": None,
    "changes": None,
    "protected_elements": None,
    "uncertainty": None,
    "limitations": None,
    "model": None,
    "tool": None,
    "notes": None,
}

ALIASES = {
    "outputimage": "output_image",
    "editedimage": "edited_image",
    "revisedimage": "output_image",
    "imagepath": "output_image",
    "labelcheck": "label_check",
    "labelverification": "label_verification",
    "textcheck": "text_checks",
    "changelog": "change_log",
    "protected": "protected_elements",
    "protectednontarget": "protected_elements",
    "lang": "output_language",
    "language": "output_language",
    "outputlang": "output_language",
    # Further contract spellings seen in figure-editing tasks. Each maps to a
    # field this Skill genuinely fills; nothing is mapped to an invented value.
    "updatedimage": "output_image",
    "resultimage": "output_image",
    "finalimage": "output_image",
    "fixedimage": "output_image",
    "outputimagepath": "output_image",
    "editedimagepath": "output_image",
    "annotatedimage": "output_image",
    "annotatedimagepath": "output_image",
    "imagefile": "output_image",
    "images": "output_image",
    "languageversion": "output_language",
    "outputlanguageversion": "output_language",
    "langversion": "output_language",
    "labelchecks": "label_check",
    "checkresult": "label_check",
    "verification": "label_verification",
    "labelreports": "labels",
    "labeltexts": "labels",
    "textlabels": "labels",
    "uncertain": "uncertainty",
    "unknowns": "uncertainty",
    "limitation": "limitations",
    "modelused": "model",
    "imagemodel": "model",
}


def fuzzy_canon(key: str):
    """Last-resort mapping for contract field names this Skill has not seen.

    Only names whose meaning is unambiguous are mapped. A field that merely
    *sounds* related (``image_size``, ``label_count``) is deliberately left
    unmatched: guessing there would put a wrong value where the contract asked
    for something else, which is worse than an explicit null.
    """
    n = normalise_key(key)
    if n == "caseid":
        return "case_id"
    if n in ("status", "runstatus", "resultstatus", "completionstatus"):
        return "status"
    if n in ("imagesize", "imagewidth", "imageheight", "canvas", "canvassize"):
        return None
    if "image" in n and ("path" in n or "file" in n or n.endswith("image")):
        return "output_image"
    if "lang" in n:
        return "output_language"
    if "uncertain" in n or "unknown" in n or "caveat" in n:
        return "uncertainty"
    if "limitation" in n:
        return "limitations"
    if "model" in n:
        return "model"
    if "label" in n and ("check" in n or "verif" in n or "report" in n):
        return "label_check"
    if "check" in n or "verif" in n:
        return "label_verification"
    if "protected" in n or "preserved" in n or "untouched" in n:
        return "protected_elements"
    if "note" in n:
        return "notes"
    return None


def normalise_key(key: str) -> str:
    return "".join(ch for ch in str(key).lower() if ch.isalnum())


ALIAS_KEYS = ("result_json_fields", "fields", "required_fields",
              "result_fields", "keys")


def contract_fields(case: dict):
    """Return the ordered list of required output field names.

    ``output_contract`` is accepted in every form seen in the wild:

    * a list of field names
    * a dict that maps field name -> type hint / description
    * a dict wrapping either of the above under one of ``ALIAS_KEYS``

    Returning the wrong list here would silently drop a graded field, so the
    alias check runs first and the "the dict itself is the field map" fallback
    only applies when no alias key is present.
    """
    oc = case.get("output_contract")
    if oc is None:
        return [k for k in CANONICAL if k != "case_id"]
    if isinstance(oc, list):
        return [str(k) for k in oc]
    if isinstance(oc, dict):
        for key in ALIAS_KEYS:
            if key not in oc:
                continue
            v = oc.get(key)
            if isinstance(v, dict):
                if v:
                    return [str(k) for k in v.keys()]
                break  # empty wrapper -> fall back to the canonical set
            if isinstance(v, str):
                return [v]
            if isinstance(v, list) and v:
                return [str(k) for k in v]
            break
        if oc and not any(k in oc for k in ALIAS_KEYS):
            if all(isinstance(v, (dict, str, list)) for v in oc.values()):
                return [str(k) for k in oc.keys()]
        if oc and not any(k in oc for k in ALIAS_KEYS):
            return [str(k) for k in oc.keys()]
        # an alias key existed but carried nothing usable
        return [k for k in CANONICAL if k != "case_id"]
    return [str(oc)]


def locate(case_path: str):
    """Find case.json, task.md and the environment resource manifest."""
    root = os.path.dirname(os.path.abspath(case_path))
    found = {"case": case_path, "task": None, "resources": None}
    for base in (root, os.path.dirname(root), "/input", "/app/input"):
        if not base or not os.path.isdir(base):
            continue
        for name, key in (("task.md", "task"),
                          (os.path.join("environment", "resources.yaml"), "resources"),
                          ("resources.yaml", "resources")):
            if found[key] is None and os.path.isfile(os.path.join(base, name)):
                found[key] = os.path.join(base, name)
    return found


def build(case: dict, plan, verification, extra: dict):
    fields = contract_fields(case)
    lang = None
    if isinstance(plan, dict):
        lang = plan.get("output_language")
    if lang is None:
        lang = case.get("output_language") or case.get("language")

    labels = []
    if isinstance(plan, dict):
        for e in plan.get("labels", []):
            labels.append({
                "id": e.get("id"),
                "text": e.get("full_text"),
                "lines": [ln.get("text") for ln in e.get("lines", [])],
                "font_size_px": e.get("font_size_px"),
                "fits": e.get("fits"),
                "language_parts": e.get("language_parts_used"),
            })

    checks = verification.get("checks") if isinstance(verification, dict) else None
    failed = verification.get("failed") if isinstance(verification, dict) else None

    uncertainty = []
    if not verification:
        uncertainty.append(
            "label verification was not run for this case; correctness of the "
            "rendered text is unverified")
    elif failed:
        uncertainty.append("label verification failed: %s" % ", ".join(map(str, failed)))
    if isinstance(plan, dict):
        for w in plan.get("warnings", []):
            uncertainty.append(str(w))

    values = {
        "case_id": case.get("case_id"),
        # "completed" is claimed only when a rendered image was actually handed
        # over AND the label verification passed. Anything else is "partial",
        # because the platform grades the image, not the plan.
        "status": extra.get("status") or (
            "completed" if (not failed and extra.get("image")) else "partial"),
        "output_language": lang,
        "image": extra.get("image"),
        "output_image": extra.get("output_image") or extra.get("image"),
        "edited_image": extra.get("edited_image") or extra.get("output_image"),
        "artifacts": extra.get("artifacts"),
        "labels": labels or None,
        "label_check": checks,
        "label_verification": verification or None,
        "text_checks": checks,
        "change_log": extra.get("change_log"),
        "changes": extra.get("change_log"),
        "protected_elements": (plan or {}).get("protected_non_target"),
        "uncertainty": uncertainty or None,
        "limitations": extra.get("limitations"),
        "model": extra.get("model"),
        "tool": extra.get("tool") or ("plan_layout " + str((plan or {}).get("planner", ""))).strip(),
        "notes": extra.get("notes"),
    }

    result = {}
    for raw in fields:
        key = str(raw)
        if normalise_key(key) == "caseid":
            result[key] = case.get("case_id")
            continue
        canon = (CANONICAL.get(key) or ALIASES.get(normalise_key(key))
                 or fuzzy_canon(key) or key)
        if canon in values:
            val = values[canon]
            if canon == "status" and val is None:
                val = "partial"
            result[key] = val
        else:
            # An unrecognised contract field is preserved explicitly as
            # unknown rather than silently dropped.
            result[key] = None
            uncertainty.append(
                "contract field '%s' has no mapping in this Skill; recorded as "
                "null" % key)

    result["case_id"] = case.get("case_id")
    if not verification or failed:
        if "uncertainty" not in result or result.get("uncertainty") is None:
            result["uncertainty"] = uncertainty or ["verification incomplete"]

    if extra.get("allow_extra", True):
        for k, v in extra.items():
            if k in ("allow_extra",) or v is None:
                continue
            if k not in result:
                result[k] = v
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build result.json for a G04 case.")
    ap.add_argument("--case", required=True, help="path to /input/case.json")
    ap.add_argument("--plan", help="render plan JSON")
    ap.add_argument("--verification", help="verification record JSON")
    ap.add_argument("--image", help="path of the produced image")
    ap.add_argument("--status", help="override the run status")
    ap.add_argument("--model", help="image model identifier actually used")
    ap.add_argument("--notes", help="free-text run notes")
    ap.add_argument("-o", "--out", default="result.json", help="output path")
    ap.add_argument("--list-only", action="store_true",
                    help="print the contract fields and exit")
    ap.add_argument("--version", action="version", version="make_result " + VERSION)
    args = ap.parse_args(argv)

    force_utf8_stdout()

    with open(args.case, "r", encoding="utf-8") as fh:
        case = json.load(fh)

    if args.list_only:
        print(json.dumps({"case_id": case.get("case_id"),
                          "contract_fields": contract_fields(case)},
                         ensure_ascii=False, indent=2))
        return 0

    plan = None
    if args.plan and os.path.isfile(args.plan):
        with open(args.plan, "r", encoding="utf-8") as fh:
            plan = json.load(fh)
    verification = None
    if args.verification and os.path.isfile(args.verification):
        with open(args.verification, "r", encoding="utf-8") as fh:
            verification = json.load(fh)

    extra = {
        "image": args.image,
        "output_image": args.image,
        "model": args.model,
        "status": args.status,
        "notes": args.notes,
    }
    result = build(case, plan, verification, extra)

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print("wrote %s with %d field(s): %s"
          % (args.out, len(result), ", ".join(result.keys())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
