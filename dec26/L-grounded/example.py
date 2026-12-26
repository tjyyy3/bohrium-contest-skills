"""Create a synthetic library and a path-specific search plan. No survey of external files."""
import json
from pathlib import Path

def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

def create(base):
    base = Path(base)
    src = base / "source"
    src.mkdir(parents=True, exist_ok=False)
    records = {}
    def add(path, text, family, version, state="active", **other):
        f = src / path
        f.parent.mkdir(exist_ok=True, parents=True)
        if text is not None:
            f.write_bytes(text.encode("utf-8"))
        records[path] = dict(group=family, version=version, status=state,
                             source="synthetic registry", **other)
    a = "方法记录：材料批次按瓶标登记。\n膜片 K-17 在 25 °C、pH 7.0 下的保留率为 82%，仅限避光 6 h。\n未测室外暴露。"
    b = "复验表\n对象,温度,酸度,终点,时长,条件,读数\n膜片 K-17,25 °C,pH 7.0,保留率,6 h,避光,74%\n膜片 K-17,25 °C,pH 7.0,保留率,6 h,光照,37%"
    # The independent replication deliberately has no negation marker.
    add("team-a/observation.md", a, "film", "r2", id="A", primary=True, replaces=["archive/observation.md"])
    add("team-b/recheck.csv", b, "film", "r1", id="B")
    add("archive/observation.md", "膜片 K-17 在 25 °C、pH 7.0 下避光 6 h 的保留率是多少？旧表为 98%。", "film", "r1", "superseded", id="A")
    for n in range(4):
        add(f"mirror/{n}.txt", a, "film", "r2", id="A")
    add("background/review.txt", "膜片 K-17 在 25 °C、pH 7.0 下避光 6 h 的保留率是多少？综述仅提出待解问题。", "film", "r5", role="background")
    add("team-z/observation.md", "膜片 K-17 在 25 °C、pH 7.0 下避光 6 h 的保留率是多少？在 K-17（酶项目）为 93%。", "enzyme", "r9")
    add("team-c/conditions.txt", "膜片 K-17 在 35 °C、pH 7.0 下避光 6 h 的保留率为 51%。\n膜片 K-170 在 25 °C、pH 7.0 下避光 6 h 的保留率为 61%。", "film", "r1")
    add("team-c/limit.txt", "未能证实膜片 K-17 在 25 °C、pH 7.0 下避光 6 h 的保留率超过 80%。", "film", "r1")
    add("admin/change.txt", "内部编号调整：team-a 记录 r2 替代 archive 中的 r1。未说明出版社修订。", "register", "1", role="admin")
    for r in records.values():
        r.setdefault("role","measurement")
    queries = []
    for name, hours in [("hold","6 h"),("long","60 h")]:
        queries.append(dict(id=name, text=f"膜片 K-17 在 25 °C、pH 7.0 下避光 {hours} 的保留率是多少？",
                            need=["K-17",["25 °C","25℃"],"pH 7.0","避光", hours,"保留率"],
                            where={"group":"film","status":"active","role":"measurement"}))
    write_json(src/"case.json",dict(case_id="practice",questions=[q["text"] for q in queries],
                                   output_contract={"case_id":"string","answers":"array","status":"string",
                                                    "sources":"array","uncertainty":"array","changes":"array"}))
    write_json(base/"plan.json",dict(files=records, queries=queries))
    return src

if __name__=="__main__":
    import sys
    print(create(sys.argv[1]))
