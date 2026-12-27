"""Assemble detached local records only from source-addressed evidence."""
import re
from collections import Counter
from copy import deepcopy

from ground import CITED, HEDGE, compare, filled, inspect_claim, measured_pairs, numbers
from materials import BIB, VERSION, digest, locate, problem

CORE = ("statement", "subject", "predicate", "object", "conditions", "quantities")
METHOD = ("mode", "confidence", "basis", "mapping", "join", "anchors")


def bibliographies(idx, draft, issues):
    sources = deepcopy(idx["sources"])
    for sid, fields in draft.get("metadata",{}).items():
        if sid not in sources or not isinstance(fields,dict):
            issues.append(problem("metadata_error",sid,"Unknown source or fields","Check source and metadata."))
            continue
        meta = sources[sid]["metadata"]
        for key, ref in fields.items():
            try:
                if key not in BIB:
                    raise ValueError("unknown metadata field")
                e = locate(ref,idx)
                if e["source_id"] != sid:
                    raise ValueError("metadata belongs to another source")
                entry = dict(value=e["quote"], locator=e["locator"])
                if entry not in meta.setdefault(key,[]):
                    meta[key].append(entry)
            except ValueError as exc:
                issues.append(problem("metadata_error",sid+"/"+key,str(exc),"Check field against this source."))
    for sid, s in sources.items():
        meta = s["metadata"]
        s["not_located"] = [k for k in BIB[:5] if not meta.get(k)]
        for field, entries in meta.items():
            if len({str(e["value"]) for e in entries}) > 1:
                issues.append(problem("metadata_conflict",sid+"/"+field,"Different reported values",
                                      "Keep both locations. Verify edition and correct attribution."))
        for doi in meta.get("doi",[]):
            raw = str(doi["value"])
            doi["verification"] = "syntax_only" if re.fullmatch(
                r"(?:https?://(?:dx\.)?doi\.org/|doi:\s*)?10\.\d{4,9}/\S+",raw,re.I) else "unverified_format"
            if doi["verification"] == "unverified_format":
                issues.append(problem("identifier_format",sid+"/doi","Could not recognise DOI syntax",
                                      "Check transcribed characters against source. No registry lookup."))
    return list(sources.values())


def make_record(c, spans, links, idx, sources, flags):
    assertion = {k:c[k] for k in CORE if k in c}
    prov = {k:c[k] for k in METHOD if k in c}
    source_ids = list(dict.fromkeys(e["source_id"] for e in spans))
    for i,e in enumerate(spans):
        e["evidence_id"] = c["id"] + ".e" + str(i+1)
    prov.update(evidence=spans, bindings=links, source_ids=source_ids)
    origins = [s for s in sources if s["source_id"] in source_ids]
    nid = "local-np-" + digest([idx["case_id"],c["id"],assertion,prov,origins,VERSION])[:24]
    assertion["id"] = nid + "#assertion"
    prov.update(id=nid+"#provenance", about=assertion["id"])
    pub = dict(id=nid+"#pubinfo", about=nid, publication_status="unpublished",
               generator="nano-local/"+VERSION, case_id=idx["case_id"], snapshot=idx["snapshot"])
    return dict(id=c["id"], nanopub_id=nid, assertion=assertion, provenance=prov,
                publication_info=pub, state="contested" if any(e["role"]=="opposes" for e in spans)
                else "anchored", review_notes=flags)


def prepare_draft(d):
    if not isinstance(d,dict):
        raise ValueError("draft must be a JSON object")
    for k in ("answers","claims","uncertainty","changes"):
        if k in d and not isinstance(d[k],list):
            raise ValueError(f"{k} must be a list")
    for k in ("metadata","fields","status_map","stop"):
        if k in d and not isinstance(d[k],dict):
            raise ValueError(f"{k} must be an object")
    for r in d.get("uncertainty",[]):
        if not isinstance(r,dict) or not all(filled(r.get(k)) for k in ("kind","location","reason","action")):
            raise ValueError("uncertainty requires kind, location, reason and action")
    if d.get("stop") and (d["stop"].get("status") not in ("refused","undetermined","failed")
                          or not filled(d["stop"].get("reason"))):
        raise ValueError("stop needs refused/undetermined/failed and a reason")
    if d.get("stop") and d.get("claims"):
        raise ValueError("for partial results use uncertainty with claims, not stop")
    return d


def assemble(idx, d):
    issues = list(idx["issues"]) + list(d.get("uncertainty",[]))
    sources = bibliographies(idx,d,issues)
    records, review, answers, merged = [], [], [], []
    claims = d.get("claims",[])
    counts = Counter(c["id"] for c in claims if isinstance(c,dict) and filled(c.get("id")))
    seen, aliases = {}, {}
    for i, c in enumerate(claims):
        label = f"claims/{i}"
        if not isinstance(c,dict):
            issues.append(problem("invalid_claim",label,"Expected an object","Rewrite as one proposition."))
            continue
        cid = c.get("id")
        if not filled(cid) or not re.fullmatch(r"[\w.-]+",cid) or counts[cid] != 1:
            issues.append(problem("bad_id",label,"Missing, invalid or duplicate ID","Use unique short IDs."))
            review.append(dict(location=label, candidate=c, reasons=["bad_id"]))
            continue
        errors, flags, spans, links = inspect_claim(c,idx)
        if errors:
            review.append(dict(id=cid, candidate=c, located=spans, reasons=errors))
            issues.append(problem("unresolved_claim",cid," | ".join(errors),
                                  "Inspect cited unit and context. Correct this candidate or state a gap."))
            continue
        key = digest({k:v for k,v in c.items() if k!="id"})
        if key in seen:
            aliases[cid] = seen[key]
            merged.append({"alias":cid, "kept":seen[key], "reason":"identical candidate and evidence"})
            continue
        seen[key] = cid
        record = make_record(c,spans,links,idx,sources,flags)
        records.append(record)
        if record["state"] == "contested":
            issues.append(problem("opposing_evidence",cid,"Supporting and opposing spans",
                                  "Report each version with its own scope. Do not pool."))
        for f in flags:
            issues.append(problem("review",cid,f,"Re-read scope and split or qualify as needed."))
    conflicts, separate = compare(records)
    for pair in conflicts:
        issues.append(problem("possible_conflict","/".join(pair["claims"]),pair["reason"],
                              "Compare source versions. Keep both findings separate."))
    by_id = {r["id"]:r for r in records}
    qids = set()
    for i, a in enumerate(d.get("answers",[])):
        location = f"answers/{i}"
        try:
            if not isinstance(a,dict) or not (filled(a.get("question_id")) or type(a.get("question_id")) is int) or not filled(a.get("answer")):
                raise ValueError("need question_id and answer")
            qid = str(a["question_id"])
            if idx["question_ids"] and qid not in idx["question_ids"]:
                raise ValueError("question_id absent from case questions")
            if qid in qids:
                raise ValueError("duplicate question_id")
            ids = a.get("claims",[])
            if not isinstance(ids,list) or not all(filled(cid) for cid in ids):
                raise ValueError("claims must list IDs")
            refs = list(dict.fromkeys(aliases.get(k,k) for k in ids))
            state = a.get("state","answered")
            if state not in ("answered","conflict","unknown","partial"):
                raise ValueError("state must describe answerability")
            if any(k not in by_id for k in refs):
                raise ValueError("unresolved claim reference")
            if not refs and state != "unknown":
                raise ValueError("a positive answer needs a grounded reference")
            if state == "answered" and any(by_id[k]["state"]=="contested" for k in refs):
                raise ValueError("mention competing interpretations and mark conflict or partial")
            if state=="conflict" and not any(e["role"]=="opposes" for k in refs
                                              for e in by_id[k]["provenance"]["evidence"]) and len(refs)<2:
                raise ValueError("cite competing evidence")
            if state in ("unknown","partial") and not any(u["location"]==qid for u in issues):
                raise ValueError("supply uncertainty at question_id for the missing fact")
            if refs:
                cited = "\n".join(e["quote"] for cid in refs for e in by_id[cid]["provenance"]["evidence"]
                                  if e["role"]!="opposes")
                modes = {by_id[cid]["provenance"]["mode"] for cid in refs}
                if modes=={"cited"} and not (CITED.search(a["answer"]) or re.search(
                        r"reported|cited|attributed|引用|引述|转述|前人|报道|二手|据.{0,12}报告",a["answer"],re.I)):
                    raise ValueError("indicate that the finding is cited work")
                if modes <= {"hypothesis","inference"} and not (HEDGE.search(a["answer"]) or
                        re.search("inferred|推断|推论",a["answer"],re.I)):
                    raise ValueError("keep qualification of indirect evidence")
                measurements = "\n".join(q["value"]+" "+q.get("unit","") for cid in refs
                                         for q in by_id[cid]["assertion"].get("quantities",[]))
                support = cited + "\n" + measurements
                unlinked = numbers(a["answer"]) - numbers(support)
                wrong_units = measured_pairs(a["answer"]) - measured_pairs(support)
                if unlinked or wrong_units:
                    if not filled(a.get("derivation")):
                        raise ValueError("unsupported number or unit: " + ", ".join(sorted(unlinked) +
                                         [v+" "+u for v,u in sorted(wrong_units)]))
                    issues.append(problem("derived",qid,"Author supplied a derivation for additional numbers",
                                          "Independently recompute with units and cited inputs."))
            qids.add(qid)
            answers.append(dict(a,claims=refs,state=state))
        except ValueError as exc:
            issues.append(problem("answer_error",location,str(exc),"Repair question links and state."))
            review.append(dict(location=location, candidate=a, reasons=[str(exc)]))
    for qid in idx["question_ids"]:
        if qid not in qids:
            issues.append(problem("missing_answer",qid,"No checked answer for this question",
                                  "Answer with claim IDs or state unknown and give the specific gap."))
    if d.get("stop"):
        stop = d["stop"]
        issues.append(problem(stop["status"],stop.get("location","case"),stop["reason"],
                              stop.get("action","Review source availability and task boundary.")))
    if records:
        status = "partial" if issues else "success"
    elif d.get("stop"):
        status = d["stop"]["status"]
    elif any(u["kind"]=="parse_error" for u in issues) and not idx["units"]:
        status = "failed"
    else:
        status = "undetermined"
    if not records and not issues:
        issues.append(problem("no_claim","case","No grounded assertion",
                              "Supply a draft or record the material or interpretation gap."))
    reason = f"{len(records)} anchored, {len(review)} held for review"
    if issues:
        reason += ". " + " | ".join(dict.fromkeys(u["kind"] for u in issues))
    changes = [dict(action="index", selections=idx["pick"], unit_count=len(idx["units"]),
                    snapshot=idx["snapshot"]),
               dict(action="bind", version=VERSION, candidates=len(claims), retained=len(records),
                    duplicates=merged, held=len(review))]
    if d.get("fields"):
        changes.append(dict(action="project",fields=list(d["fields"]),method="author mapping and local pointers"))
    if d.get("changes"):
        changes.append(dict(action="author_notes", details=d["changes"]))
    return dict(case_id=idx["case_id"],status=status,status_reason=reason,answers=answers,
                nanopublications=records, sources=sources, uncertainty=issues, conflicts=conflicts,
                different_scopes=separate, review=review, change_records=changes)
