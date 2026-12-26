"""Small independent synthetic recovery exercise. Run only in a new directory."""
import json
from pathlib import Path
import subprocess
import sys

from library import load,save,sha

def exercise(folder):
    base=Path(folder).resolve()
    base.mkdir(parents=True,exist_ok=False)
    src=base/"materials"
    src.mkdir()
    work=base/"work"
    out=base/"out"
    def cli(*args,expect_error=False):
        command=[sys.executable,"-B",str(Path(__file__).with_name("ground.py")),*map(str,args)]
        res=subprocess.run(command,capture_output=True,encoding="utf-8",timeout=60)
        if expect_error:
            if res.returncode!=2 or "same bytes and location" not in res.stderr:
                raise ValueError("copy conflict did not fail as expected: "+res.stderr)
        elif res.returncode:
            raise ValueError(res.stderr)
        return res.stdout
    # Registry digests are fixed before candidate files are created.
    original=b"Batch Z9: no plateau at 22 C.\nA second reading is required.\n"
    other=b"Batch Z9: follow-up curve was not archived.\n"
    registered=sha(original)
    missing=sha(other)
    assets=[
        {"name":"expected/run.txt","key":"Z","revision":"s2","rights":"read","digest":registered},
        {"name":"expected/other.txt","key":"Y","revision":"s1","rights":"read","digest":missing},
        {"name":"mirror.txt","key":"Z","revision":"s2","rights":"read","digest":registered},
        {"name":"closed.txt","key":"L","revision":"s1","rights":"deny","digest":missing}]
    case={"case_id":"repair-practice","assets":assets,"jobs":{"spot":"Batch Z9 plateau"},
          "output_contract":{"required_fields":["case_id","result","status","pending","operations"]}}
    save(src/"case.json",case)
    (src/"mirror.txt").write_bytes(original)
    (src/"closed.txt").write_bytes(b"excluded synthetic record")
    plan={"bind":{
        "files":{"at":"/assets","map":{"path":"/name","id":"/key","version":"/revision",
                                         "access":"/rights","sha256":"/digest"}},
        "queries":{"at":"/jobs","map":{"id":"@key","text":""}}},
        "files":{"expected/run.txt":{"restore_from":"mirror.txt","primary":True},
                 "expected/other.txt":{"restore_from":"mirror.txt"}},
        "queries":[{"id":"spot","need":["Z9","plateau"]}]}
    save(base/"plan.json",plan)
    print(cli("build",src,work,out,"--plan",base/"plan.json").strip())
    inv=load(out/"kb/inventory.json")
    files={r["path"]:r for r in inv["files"]}
    actions={r["path"]:r for r in inv["repairs"]}
    if not (actions["expected/run.txt"]["state"]=="verified_copy"
            and (out/"kb/recovered/expected/run.txt").read_bytes()==original
            and not (src/"expected").exists()
            and actions["expected/other.txt"]["state"]=="blocked"
            and not (out/"kb/recovered/expected/other.txt").exists()
            and files["closed.txt"]["state"]=="restricted"
            and "sha256" not in files["closed.txt"]):
        raise ValueError("unexpected recovery or permission state")
    recovered=files["expected/run.txt"]["doc"]+".1"
    mirror=files["mirror.txt"]["doc"]+".1"
    packet={"result":{"status":"partial","result":{"$cite":recovered},
                      "pending":["expected/other.txt: wrong donor","closed.txt: restricted"],
                      "operations":inv["repairs"]},
            "checks":[{"at":"/result","q":"spot","state":"qualified","use":[recovered],
                       "gap":"Only one distinct recording. Obtain the missing record."},
                      {"at":"/operations","state":"qualified","records":["/repairs/0","/repairs/1"],
                       "gap":"One donor mismatched. Request the registered bytes."}]}
    invalid={**packet,"checks":[{**packet["checks"][0],"state":"conflict","against":[mirror]}]}
    save(base/"duplicate-test.json",invalid)
    cli("finish",work,base/"duplicate-test.json",expect_error=True)
    save(base/"draft.json",packet)
    print(cli("finish",work,base/"draft.json").strip())
    print(cli("replay",src,out,"--show",recovered).splitlines()[0])
    print("Synthetic checks passed. One copy verified, one mismatch blocked, one restricted, duplicate conflict rejected.")

if __name__=="__main__":
    exercise(sys.argv[1])
