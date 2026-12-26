"""Offline regression suite. Usage: python -B tests/verify.py WORK."""
from copy import deepcopy
from itertools import product
from math import isclose
from pathlib import Path
from random import Random
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from sources import parse, read, save, scan, segments, year_of
from contract import validate, verify_bindings
from review import analyze
from windows import timeline, sensitivity


class Ledger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = ROOT/"examples/input"
        cls.index = scan(cls.src,WORK/"demo")
        cls.texts = {x["ref"]:x["fields"] for x in segments(WORK/"demo")}
        cls.plan = read(ROOT/"examples/review.json")
        cls.result = analyze(cls.index,cls.texts,cls.plan)

    def compute(self, p, index=None):
        return analyze(self.index if index is None else index,self.texts,p)

    def test_hand_sets(self):
        a = self.result
        self.assertEqual(a["flow"],dict(total=10,include=8,exclude=1,duplicate=1))
        self.assertEqual(a["primary"]["undated"],["U"])
        self.assertEqual(a["reassigned"],["C"])
        self.assertEqual(a["date_audit"]["paired_basis_ids"],["C"])
        self.assertEqual(self.index["duplicates_to_check"],[{"by":"title","ids":["C","P"]}])
        self.assertEqual(a["alternative"]["assigned"]["C"]["via"],"P")
        self.assertEqual([y["ids"] for y in a["primary"]["annual"]],
                         [["A","B"],[],["C","D"],["E","F","G"]])
        self.assertEqual([y["ids"] for y in a["alternative"]["annual"]],
                         [["A","B"],["C"],["D"],["E","F","G"]])
        self.assertNotIn("relative_change",a["primary"]["annual"][2]["observed_yoy"])
        self.assertNotIn("low",a["primary"]["annual"][1]["topics"]["载荷"])
        self.assertEqual(a["evolution"]["polysemy_to_review"]["循环法"],["表征/成像","载荷/重复"])
        self.assertEqual([v["primary_time"] for v in a["events"]],["ordered","overlap_or_reversed"])
        for sequence in a["events"][0]["term_checks"].values():
            self.assertEqual(sequence[0]["old_at_or_after"],["F"])
            self.assertEqual(sequence[0]["new_at_or_before"],[])
        earlier = deepcopy(self.plan)
        earlier["events"][0]["before"]=["F"]
        earlier["events"][0]["after"]=["C"]
        delayed=self.compute(earlier)["events"][0]
        self.assertEqual(delayed["primary_time"],"overlap_or_reversed")
        # E is simultaneous with F, and D's homonymous imaging method is not load cycling.
        self.assertEqual(delayed["term_checks"]["primary"][0]["new_at_or_before"],["C","E"])
        j = a["sensitivity"][0]["topics"]["载荷/重复"]["joint"]
        self.assertEqual((j["low"],j["high"]),(-0.5,0.8))
        self.assertEqual(a["primary"]["stages"][1]["topics"]["载荷/重复"]["unresolved"],["G"])
        self.assertEqual([x["id"] for x in a["primary"]["stages"][1]["representatives"]["selected"]],
                         ["C","D","E","F"])

    def test_literal_control(self):
        # Same documents, exact term in abstract, one row one vote.
        raw = [parse(x) for x in (self.src/"studies.jsonl").read_text(encoding="utf-8").splitlines()]
        yearly = [next((r[k] for k in ("print_year","online_year","year","preprint_year") if k in r),
                       None) for r in raw]
        literal = sorted(r["record_id"] for r in raw if "循环法" in r["abstract"])
        coded = sorted(i for p in self.result["primary"]["stages"] for i in p["topics"]["载荷/重复"]["ids"])
        self.assertEqual([yearly.count(y) for y in range(2019,2023)],[2,2,2,3])
        self.assertEqual(literal,["C","D","E","P","X"])
        self.assertEqual(coded,["A","C","E","F"])
        print("Literal row control",literal,"| reviewed operation",coded)

    def test_countercheck(self):
        self.assertEqual([x["status"] for x in self.result["checks"]],["conflict","bounded_limit"])
        p = deepcopy(self.plan)
        c = p["checks"][1]
        del c["verdicts"]["U"]
        self.assertEqual(self.compute(p)["checks"][1]["status"],"incomplete")
        c["verdicts"]["U"] = ["direct","invalid unmatched control","-???"]
        with self.assertRaises(ValueError):
            self.compute(p)
        p = deepcopy(self.plan)
        p["rows"]["E"]["cluster"]="F"
        self.assertEqual(self.compute(p)["checks"][0]["status"],"within_cluster_disagreement")
        idx=deepcopy(self.index)
        idx["issues"]=[["unread.pdf","PermissionError"]]
        self.assertEqual(self.compute(p,idx)["checks"][1]["status"],"incomplete")

    def test_actual_added_counterexample(self):
        # Add a new matching record with an actual source string to the controlled fixture.
        raw=(self.src/"studies.jsonl").read_text(encoding="utf-8")
        row='{"record_id":"H","title":"湿态复核","year":2022,"abstract":"在 −5 °C 湿态下用循环法重复载荷 10 次，未见裂纹。"}'
        f=WORK/"more.jsonl"
        f.write_text(raw+row+"\n",encoding="utf-8")
        p=deepcopy(self.plan)
        p["rows"]["H"]={"decision":"include","why":"有湿态观察","role":"湿态核查","context":"低温湿态",
                        "finding":"未见裂纹","quote":parse(row)["abstract"],"tags":{"载荷/重复":"循环法"}}
        p["checks"][0]["verdicts"]["H"]=["near","非干态","+-++"]
        p["checks"][1]["verdicts"]["H"]=["oppose","有湿态阴性结果","++++"]
        idx=scan(f,WORK/"added")
        data={x["ref"]:x["fields"] for x in segments(WORK/"added")}
        a=analyze(idx,data,p)
        self.assertEqual(a["checks"][1]["status"],"addressed")
        self.assertEqual(a["checks"][1]["direct_ids"],["H"])

    def test_anchors_and_years(self):
        for change in [{"quote":"原文没有这句话"}, {"tags":{"载荷/重复":"振动"}},
                       {"dates":{"print":{"quote":"未测湿态","why":"校订","value":2020}}},
                       {"ref":self.index["items"]["F"]["ref"],"quote":self.plan["rows"]["F"]["quote"],
                        "tags":{"载荷/重复":"往复法"}}]:
            p=deepcopy(self.plan)
            p["rows"]["E"].update(change)
            with self.assertRaises(ValueError):
                self.compute(p)
        p=deepcopy(self.plan)
        p["rows"]["F"].update(quote="见裂纹。湿态尚未验证。",tags={})
        self.assertIn("quote_context_review",self.compute(p)["uncertainty"])
        self.assertEqual(year_of({"date-parts":[[2020,2,29]]}),2020)
        for invalid in ("2019-02-29","2019/2020","volume 2019","2020-13"):
            self.assertIsNone(year_of(invalid))

    def test_boundaries(self):
        p=deepcopy(self.plan)
        p.update(coverage="unknown",partial=[2022],scope_breaks=[2021],max_reps=1)
        a=self.compute(p)
        self.assertEqual(set(a["primary"]["comparisons"][0]["caveats"]),
                         {"partial_year","scope_change","unknown_coverage"})
        self.assertTrue(a["primary"]["stages"][1]["representatives"]["uncovered_topics"])
        self.assertEqual(a["primary"]["nonpartial"][1]["ids"],["C","D"])
        self.assertEqual(a["primary"]["nonpartial"][1]["mean"],2)
        p=deepcopy(self.plan)
        p["windows"]=[]
        self.assertIn("qualitative_only",self.compute(p)["uncertainty"])
        p["windows"]=[[2019,2021,"a"],[2021,2022,"b"]]
        with self.assertRaises(ValueError):
            self.compute(p)
        p.update(rows={},checks=[],events=[],windows=[[2019,2021,"a"],[2022,2022,"b"]])
        a=self.compute(p)
        self.assertIn("empty_inclusion",a["uncertainty"])
        self.assertEqual(a["flow"]["pending"],10)

    def test_custom_table(self):
        root=WORK/"in"
        root.mkdir()
        (root/"r.tsv").write_text("编号\t任务名\t采集标年\t发表时间\t摘要\n"
             "Z\t计时校准\t2019\t2020\t时钟校准的偏差降低。\n"
             "Z\t传感元件\t2021\t2021\t未报告漂移方向。\n",encoding="utf-8")
        idx=scan(root,WORK/"table",{"title":"任务名","listed":["采集标年","发表时间"]})
        self.assertEqual(list(idx["items"]),["Z","Z~"])
        self.assertTrue(idx["items"]["Z"]["flags"])
        self.assertEqual(idx["items"]["Z~"]["years"],{"listed":2021})
        self.assertTrue(scan(root,WORK/"cut",{"title":"任务名"},1)["issues"])
        save(root/"case.json",{"case_id":"z","sources":[{"parts":[{"id":"R","title":"校准","year":2002}]}]})
        idx=scan(root,WORK/"nested")
        self.assertIn("/sources/0/parts/0",idx["items"]["R"]["ref"])

    def test_transcribed_values(self):
        b={"/table/0/ratio":"/primary/stages/1/topics/载荷~1重复/low",
           "/table/0/denom":"/primary/stages/1/n",
           "/decision":"/checks/0/status","/reference":"/evidence_matrix/C/anchors/0/ref"}
        report={"table":[{"ratio":3/5,"denom":5}],"decision":"conflict","reference":"studies.jsonl#L3/"}
        self.assertFalse(verify_bindings(report,self.result,b))
        report["table"][0].update(ratio=0.8)
        report["decision"]="bounded_limit"
        self.assertEqual(len(verify_bindings(report,self.result,b)),2)
        with self.assertRaises(ValueError):
            verify_bindings(report,self.result,{"/decision":"/checks/99/status"})
        self.assertTrue(verify_bindings({"k":True},{"k":1},{"/k":"/k"}))

    def test_shape(self):
        ok={"case_id":"Q","rows":[{"k":"data"}]}
        for contract in (["case_id","rows"],{"required_fields":[{"name":"rows","type":"array"}]},
                         {"rows":[{"k":"string"}]}, {"type":"object","required":["rows"],"properties":{
                         "rows":{"type":"array","items":{"type":"object","required":["k"]}}}}):
            self.assertFalse(validate(ok,"Q",contract)[0])
            self.assertTrue(validate({"case_id":"Q"},"Q",contract)[0])
        self.assertTrue(validate(ok,"Q",{"rows":[{"missing":"number"}]})[0])
        self.assertTrue(validate({"case_id":"Q","text":" "},"Q",["text"])[0])
        self.assertTrue(validate(ok,"Q","proofread text manually")[1])
        for bad in ('{"a":1,"a":2}','{"x":1e999}','{"n":NaN}'):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_joint_oracle(self):
        # Enumerate complete assignments without using the optimized bounds or deletion formula.
        rng=Random(82513)
        trials=240
        tested=0
        for trial in range(trials):
            n=rng.randrange(2,10)
            ids=list(map(str,range(n)))
            groups={i:str(rng.randrange(1+n//2)) for i in ids}
            codes={i:rng.choice((0,1,None)) for i in ids}
            uncertain=[i for i in ids if codes[i] is None]
            windows=[[0,1]+[rng.randrange(2) for _ in ids[2:]], [rng.randrange(2) for _ in ids]]
            records={i:dict(years={"print":2010+windows[0][int(i)],"online":2010+windows[1][int(i)]},
                            via={"print":i,"online":i},cluster=groups[i],role="R",tags={"a":"x"},
                            codes=["a"] if codes[i]==1 else [],
                            coding="partial" if codes[i] is None else "complete") for i in ids}
            p={"windows":[[2010,2010,"A"],[2011,2011,"B"]],"coverage":"complete"}
            series=[timeline(records,p,[b],["a"]) for b in ("print","online")]
            joint=sensitivity(*series,[])[0]["topics"]["a"]["joint"]
            values=[]
            undefined=False
            for dates in windows:
                for drop in [None]+sorted(set(groups.values())):
                    sides=[[i for i,y in zip(ids,dates) if y==j and groups[i]!=drop] for j in (0,1)]
                    if not all(sides):
                        undefined=True
                        continue
                    for assignment in product((0,1),repeat=len(uncertain)):
                        full={**codes,**dict(zip(uncertain,assignment))}
                        shares=[sum(full[i] for i in part)/len(part) for part in sides]
                        values.append(shares[1]-shares[0])
                        tested+=1
            self.assertTrue(isclose(joint["low"],min(values),abs_tol=1e-12))
            self.assertTrue(isclose(joint["high"],max(values),abs_tol=1e-12))
            self.assertEqual(joint["any_undefined"],undefined)
        print(f"Joint bounds: {trials} corpora, {tested} defined assignments")


if __name__ == "__main__":
    parent=Path(sys.argv.pop(1))
    parent.mkdir(parents=True,exist_ok=True)
    WORK=Path(tempfile.mkdtemp(prefix="verify-",dir=parent))
    unittest.main(verbosity=2)
