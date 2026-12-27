"""One-command, offline demonstration. All materials are synthetic."""
from contextlib import closing
import csv
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import sys

sys.dont_write_bytecode=True
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/"scripts"))
from make import create
from chain import run
from tables import dump, inspect, read_json
from verify import verify

# Independent path, specific to this fixture's unsigned integer strings.
SQL = """
WITH good AS (
 SELECT DISTINCT meter, tick, CAST(p_mW AS REAL)/1000 AS w
 FROM samples
 WHERE p_mW <> '' AND p_mW NOT GLOB '*[^0-9]*'
 AND CAST(p_mW AS REAL) BETWEEN 0 AND 20000
), per_meter AS (
 SELECT meter, AVG(w) AS mw, SUM(w) AS sw, COUNT(*) AS n
 FROM good GROUP BY meter
)
SELECT mode, COUNT(*), AVG(mw), SUM(sw)/SUM(n)
FROM per_meter JOIN registry ON meter=asset
GROUP BY mode ORDER BY mode
"""


def reference(root):
    with closing(sqlite3.connect((root/"telemetry.db").as_uri()+"?mode=ro",uri=True)) as db:
        a,b=db.execute(SQL).fetchall()
    return dict(equal_meter=b[2]-a[2],pooled=b[3]-a[3],groups=[a,b])


def replace(root,value):
    with closing(sqlite3.connect(root/"telemetry.db")) as db:
        db.execute("UPDATE samples SET p_mW=? WHERE meter='008'",(value,))
        db.commit()
    path=root/"readings.csv"
    with path.open(encoding="utf-8",newline="") as f:
        rows=list(csv.reader(f))
    for row in rows:
        if row[0]=="008":
            row[2]=value
    with path.open("w",encoding="utf-8",newline="") as f:
        csv.writer(f,lineterminator="\n").writerows(rows)


def demo(base,faults):
    base.mkdir(parents=True,exist_ok=False)
    os.environ["MPLCONFIGDIR"]=str(base/"plot-cache")
    source=base/"input"
    create(source)
    dump(base/"inventory.json",inspect(source))
    plan=here/"plan.json"
    def process(tag,root,code=0,config=plan):
        out=base/tag
        actual=run(root,config,out,here/"extend.py")
        if actual!=code:
            raise SystemExit(f"{tag} returned {actual}, inspect {tag}/result.json")
        res=read_json(out/"result.json")
        if "statistics" in res:
            gold=reference(root)
            print(tag,"Independent SQL",gold)
            effect=res["effects"][0]
            if not (math.isclose(gold["equal_meter"],effect["difference"],abs_tol=1e-10)
                    and math.isclose(gold["pooled"],effect["weight_check"]["record_difference"],abs_tol=1e-10)):
                raise SystemExit("Independent calculation disagrees")
        if verify(out,base/"report" if tag=="repeat" else None)!=code:
            raise SystemExit("Audit did not preserve status")
    process("report",source)
    if not faults:
        return
    process("repeat",source)
    for tag,value,code in [("changed","6000",0),("bad_value","off",2)]:
        root=base/(tag+"_input")
        create(root)
        replace(root,value)
        process(tag,root,code)
    for tag,sql in [
        ("duplicate_key","INSERT INTO registry VALUES('001','B')"),
        ("unmatched","UPDATE registry SET asset='1' WHERE asset='001'"),
        ("copy_drift","UPDATE samples SET p_mW='6000' WHERE meter='008'")]:
        root=base/(tag+"_input")
        create(root)
        with closing(sqlite3.connect(root/"telemetry.db")) as db:
            db.execute(sql)
            db.commit()
        process(tag,root,3)
    wrong=read_json(plan)
    wrong["source"]="telemetry.db::archive"
    dump(base/"wrong_table.json",wrong)
    process("wrong_table",source,3,base/"wrong_table.json")
    root=base/"missing_input"
    root.mkdir()
    for name in ("case.json","task.md","dictionary.md","telemetry.db"):
        shutil.copyfile(source/name,root/name)
    process("missing",root,3)


if __name__=="__main__":
    if len(sys.argv) not in (2,3) or len(sys.argv)==3 and sys.argv[2]!="--faults":
        raise SystemExit("python -B example/demo.py NEW_DIRECTORY [--faults]")
    demo(Path(sys.argv[1]).resolve(),"--faults" in sys.argv)
