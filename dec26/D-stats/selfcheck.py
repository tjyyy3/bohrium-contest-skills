"""Run synthetic regression checks in a fresh user-chosen directory. No downloads."""
import argparse
import csv
import io
import itertools
import math
import sqlite3
import statistics
import sys
from contextlib import redirect_stdout, closing
from pathlib import Path

sys.dont_write_bytecode = True
from stats import run_case
from tables import compare, preview, read_json, write
from review import audit, read_lines


def require(cond, label):
    if not cond:
        raise AssertionError(label)


def exercise(root):
    root.mkdir(parents=True, exist_ok=False)
    example = Path(__file__).parent/"example"
    with (example/"film.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    plan = read_json(example/"plan.json")
    checks = []

    def passed(label):
        checks.append(label)
        print("ok",label)

    def trial(tag, source, changes, expected, phrase=""):
        if isinstance(source,list):
            file = root/(tag+".csv")
            with file.open("w",encoding="utf-8",newline="") as f:
                writer = csv.DictWriter(f,fieldnames=list(source[0]),lineterminator="\n")
                writer.writeheader()
                writer.writerows(source)
        else:
            file = source
        config = root/(tag+".json")
        write(config,{**plan,"source":file.name,**changes})
        result = run_case(config,root/tag,plot=False)
        require(result["status"]==expected and phrase in " ".join(result["blockers"]), (tag,result["blockers"]))
        if expected!="ok":
            require("estimate" not in result,tag+" leaked inference")
        passed(tag)
        return result

    ref = run_case(example/"plan.json",root/"paired",plot=False)
    require(ref["status"]=="ok",ref["blockers"])
    require(not audit(root/"paired")["errors"],"evidence check")
    units = list(read_lines(root/"paired"/"units.jsonl"))
    diffs = [u["delta"] for u in units if u["included"]]
    manual = [1,2,1,3,2,2,3,1,2,2,3,10]
    require(diffs==manual and sum(diffs)==32 and sum(x*x for x in diffs)==150,"paired differences")
    e = ref["estimate"]
    signs = [sum(bits) for bits in itertools.product([0,1],repeat=len(manual))]
    prob = sum(s in (0,len(manual)) for s in signs)/len(signs)
    mass = sum(3<=s<=9 for s in signs)/len(signs)
    require(e["p"]==prob and e["coverage_lower_bound"]==mass and e["ci"]==[1,3],"sign enumeration")
    require(e["estimate"]==statistics.median(manual) and e["practical"]["interval_position"]=="unresolved",
            "median and practical statement")
    require([u["unit"] for u in units if not u["included"]]==[["F13"],["F14"]],"loss accounting")
    require(units[1]["cells"]["scan"]["rows"]==[4,6],"replicates and duplicate")
    passed("hand differences and all sign assignments")
    import runpy
    text = io.StringIO()
    with redirect_stdout(text):
        raw = runpy.run_path(str(example/"plain.py"))
    (root/"plain.txt").write_text(text.getvalue(),encoding="utf-8")
    naive = raw["means"]["scan"]-raw["means"]["ref"]
    require(math.isclose(naive,8/7),"row contrast")
    write(root/"contrast.json",{"source":"film.csv","row_means_difference":naive,
                                "complete_unit_difference_mean":statistics.mean(diffs),
                                "complete_unit_difference_median":statistics.median(diffs)})
    passed("same input, row and unit contrasts kept separately")
    reverse = trial("row_order",rows[::-1],{},"ok")
    require(reverse["estimate"]==e,"sort order changed the estimate")
    opposite = trial("reverse_levels",rows,{"levels":["scan","ref"]},"ok")["estimate"]
    require(opposite["estimate"]==-e["estimate"] and opposite["ci"]==[-3,-1] and opposite["p"]==e["p"],
            "reverse contrast")
    trial("unit_overlap",rows,{"design":"independent","method":"welch"},"partial","multiple independent")
    trial("repeat_unresolved",rows,{"replicates":"reject"},"partial","Repeated unit")
    trial("loss_ceiling",rows,{"max_loss":.10},"partial","max_loss")
    trial("incompatible",rows,{"levels":["scan","ref","third"]},"partial","two levels")
    trial("shape",rows,{"method":"paired_t"},"partial","shape")
    trial("conflicting_key",rows+[dict(rows[3],film_um="62")],{},"partial","colliding")
    fields = dict(plan["fields"],film_um={"kind":"number","missing":["ND"]})
    trial("unknown_unit",rows,{"fields":fields},"partial","Unknown unit")
    for label,unit in [("unknown_text","未提供"),("ambiguous_unit","µm / nm")]:
        spec = dict(plan["fields"],film_um={"kind":"number","unit":unit,"missing":["ND"]})
        trial(label,rows,{"fields":spec},"partial","Unknown unit")
    tied = trial("real_zero",[dict(r,film_um="50") if r["read_id"]=="R02" else r for r in rows],{},"ok")
    require(tied["estimate"]["zero"]==1 and tied["estimate"]["p"]==26/4096,"zero retained in n")
    trial("wrong_type",[dict(rows[0],film_um="50 mg")]+rows[1:],{},"partial","Invalid analysis")
    trial("too_small",rows[:3]+[rows[3]],{},"partial","three units")
    trial("constant",[dict(r,film_um="3") for r in rows],{},"partial","No variation")
    trial("missing_file",root/"absent.db",{"table":"readings"},"missing_material","Missing table")
    bad = root/"invalid.sqlite"
    bad.write_text("damaged synthetic input",encoding="utf-8")
    trial("corrupt_db",bad,{"table":"readings"},"run_failed","DatabaseError")

    db = root/"readings.sqlite"
    with closing(sqlite3.connect(db)) as con:
        con.execute('CREATE TABLE "film readings" (id TEXT, sample TEXT, tool TEXT, microns, recipe TEXT, measured TEXT)')
        con.executemany('INSERT INTO "film readings" VALUES (?,?,?,?,?,?)',
                        [(r["read_id"],r["coupon"],r["gauge"],int(r["film_um"]) if r["film_um"]!="ND" else "ND",
                          r["series"],r["day"]) for r in reversed(rows)])
        con.commit()
        oracle = con.execute("""
            WITH distinct_events AS (SELECT DISTINCT * FROM "film readings"),
            per_sample AS (
              SELECT sample, avg(CASE WHEN tool='ref' THEN microns END) AS a,
                     avg(CASE WHEN tool='scan' AND typeof(microns)='integer' THEN microns END) AS b
              FROM distinct_events GROUP BY sample
            )
            SELECT count(*),sum(b-a),avg(b-a) FROM per_sample WHERE a IS NOT NULL AND b IS NOT NULL
        """).fetchone()
    require(oracle==(12,32.,32/12),"independent SQLite aggregation")
    mapping = {k:[j,"text"] for k,j in zip(rows[0],["id","sample","tool","microns","recipe","measured"])}
    write(root/"mapping.json",mapping)
    match = compare(example/"film.csv",db,"film readings",mapping)
    write(root/"matching.json",match)
    require(match["equal_projection"],"ordered SQLite comparison")
    require(preview(db,"film readings")["storage_counts"]["microns"]=={"INTEGER":28,"TEXT":1},"mixed storage")
    renamed = {mapping[k][0]:v for k,v in plan["fields"].items()}
    sql = trial("sql_renamed",db,{"fields":renamed,"record_id":["id"],"unit_id":["sample"],"group":"tool",
                                   "value":"microns","table":"film readings"},"ok")
    require(sql["estimate"]==e,"SQLite mapped estimate")
    trial("missing_table",db,{"table":"missing"},"undetermined","existing table")
    less = root/"fewer.sqlite"
    with closing(sqlite3.connect(less)) as con:
        con.execute("ATTACH DATABASE ? AS src",(str(db),))
        con.execute('CREATE TABLE "film readings" AS SELECT * FROM src."film readings" WHERE rowid!=1')
        con.commit()
    mismatch = compare(example/"film.csv",less,"film readings",mapping)
    write(root/"different.json",mismatch)
    require(mismatch["differences"]["left_only"]["records"]==1,"missing row unnoticed")
    passed("SQL aggregate, mapped multiset, storage classes and removed row")
    write(root/"checks.json",checks)
    print(len(checks),"groups passed. Raw comparison in plain.txt and paired/analysis.json.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out",required=True,type=Path)
    exercise(parser.parse_args().out)
