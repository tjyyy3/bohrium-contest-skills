"""Exercise the actual CLI on the bundled fictional tile study. No external services."""
import argparse
from pathlib import Path
import subprocess
import sys

from review import save
from sources import read, search, anchor

HERE = Path(__file__).resolve().parent
DATA = HERE / "example"


def cli(*args):
    subprocess.run([sys.executable, "-B", str(HERE/"review.py"), *map(str, args)],
                   check=True, timeout=30)


def compare(work, out):
    db = read(work/"catalog.json")["records"]
    narrow = search(db, {"title|abstract":[["shield"], ["heat loss"]]})
    selected = [r for r in out["matrix"] if r["state"] == "included"]
    target = out["claims"]["loss"]["strata"]["dry"]
    # Independent cross-check from raw series labels, without using the assigned unit field.
    series = {card["full_text"].split(",")[0].removeprefix("Series ")
              for card in read(DATA/"case.json")["cards"]
              if card["full_text"].startswith("Series ") and "dry tiles," in card["full_text"]}
    observed = {s for ids in target["by_study"].values() for s in ids}
    if observed != series or len(series) != target["n_studies"]:
        raise ValueError("Dry series mismatch")
    checked = 0
    for entry in selected:
        for fact in entry["facts"]:
            anchor(db[entry["id"]], [fact["at"], fact["quote"]])
            checked += 1
    coverage = {}
    for label, result in [("literal", narrow), ("expanded", out["search"])]:
        coverage[label] = dict(query=result["query"], hits=result["n_hits"],
                               included_found=[r["id"] for r in selected if r["id"] in result["hits"]])
    return dict(example="Synthetic only. Both queries use the same records and fields.",
                search=coverage, included=len(selected), verified_facts=checked,
                dry_supporting_reports=len(target["links"]["+"]),
                dry_supporting_series=len(target["by_study"]["support"]),
                dry_series=sorted(series), dry_profile=target["by_study"],
                dry_only_ok=target["only_ok"])


def illustrate(out):
    claim = out["claims"]["loss"]
    target = claim["strata"][claim["target"]]
    finding = [f'Fictional example only. Scope: {target["scope"]}.']
    for sign, refs in target["links"].items():
        if refs:
            finding.append(f'{sign} reports: {", ".join(refs)}.')
    finding.append(f'{target["n_studies"]} independent dry series. '
                   f'Study-level groups: {target["by_study"]}.')
    if "opposing observations" in target["flags"]:
        finding.append("Opposing observations preclude a uniform directional claim.")
    if target["by_study"]["counter"] and not target["only_ok"]["counter"]:
        finding.append("The counterexample drops out under the all-domains-ok restriction. "
                       "The main analysis retains it. This restriction does not establish benefit.")
    if claim["non_target"]:
        finding.append("Separate strata, not combined: " + ", ".join(claim["non_target"]) + ".")
    return dict(case_id=out["case_id"], status=out["status"], finding=" ".join(finding),
                ledger=out["matrix"], limits=out["limits"]+[f"{k}: {v}" for k,v in out["issues"]],
                audit={k:out[k] for k in ("protocol","search","flow","claims","changes","snapshot")})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", type=Path, help="a new directory outside the skill")
    work = ap.parse_args().work.resolve()
    cli("start", DATA, work, "--map", DATA/"map.json", "--plan", DATA/"plan.json")
    cli("build", work, "--notes", DATA/"notes.json")
    out = read(work/"review.json")
    comparison = compare(work, out)
    save(work/"comparison.json", comparison)
    result = illustrate(out)
    save(work/"result.json", result)
    cli("check", work, work/"result.json")
    print("Synthetic comparison (included reports found / all included)")
    for key, obj in comparison["search"].items():
        print(key, obj["hits"], "raw hits;", len(obj["included_found"]), "/", comparison["included"])
    print("Dry supporting reports / independent supporting series:",
          comparison["dry_supporting_reports"], "/", comparison["dry_supporting_series"])
    print(result["finding"])


if __name__ == "__main__":
    main()
