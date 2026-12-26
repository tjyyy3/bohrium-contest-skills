"""Ground a researcher-written result in a reproducible local snapshot."""
import argparse
import json
from pathlib import Path
import sys

from library import access, bind, build, inventory, lines, linked, load, read_lines, safe, save, sha, validate
from readers import extract
from search import search

VERSION = "1.0"

def emit(obj):
    print(json.dumps(obj,ensure_ascii=False,allow_nan=False))

def brief(report):
    def snippet(row):
        label=row["ref"]+" "+row["path"]+" @"+str(row["version"])+" "+row["loc"]
        for key in ("check","outside","missing","window_refs","copies"):
            if key in row:
                label+=" "+key+"="+str(row[key])
        return label+" | "+row["excerpt"][:142]+("…" if len(row["excerpt"])>142 else "")
    emit(dict(id=report["query"]["id"],coverage=report["coverage"],totals=report["totals"],
              hits=[snippet(r) for r in report["hits"][:5]],
              near=[snippet(r) for r in report["near"][:3]]))

def run_queries(out,manifest,chunks,queries):
    history=out/"searches.jsonl"
    reports=read_lines(history) if history.exists() else []
    used={r["query"]["id"] for r in reports}
    new=[]
    if not isinstance(queries,list):
        raise ValueError("queries must be a list")
    for q in queries:
        record=search(manifest,chunks,q)
        if q["id"] in used:
            # Same command can be replayed without duplicating a record.
            prev=next(r for r in reports+new if r["query"]["id"]==q["id"])
            if prev!=record:
                raise ValueError("new criteria need new query id: "+q["id"])
        else:
            new.append(record)
            used.add(q["id"])
        if len(queries)<=6:
            brief(record)
        else:
            emit({"id":q["id"],"totals":record["totals"],"first_refs":[r["ref"] for r in record["hits"][:3]]})
    lines(history,reports+new)

def filehash(p):
    return sha(p.read_bytes())

def initialize(a):
    root=Path(a.root).resolve()
    work=Path(a.work).resolve()
    output=Path(a.output).resolve()
    out=output/"kb"
    if not root.is_dir() or linked(Path(a.root)):
        raise ValueError("supply a real source directory")
    if any(p==root or root in p.parents for p in (work,output)) or work==output or work in output.parents or output in work.parents:
        raise ValueError("use separate work and output directories outside source")
    case_path=Path(a.case).absolute() if a.case else root/"case.json"
    if not case_path.is_file() or linked(case_path):
        raise ValueError("provide regular case.json using --case")
    case=load(case_path)
    raw_plan=load(a.plan) if a.plan else {}
    plan=bind(raw_plan,case)
    if not isinstance(case,dict):
        raise ValueError("case must be an object")
    controls=[case_path]
    task=Path(a.task).absolute() if a.task else case_path.parent/"task.md"
    if a.task and (not task.is_file() or linked(task)):
        raise ValueError("--task must point to a readable regular file")
    if task.is_file() and not linked(task):
        controls.append(task)
    if a.plan:
        controls.append(Path(a.plan).resolve())
    if (work/"state.json").exists() or out.exists() or (output/"result.json").exists():
        raise ValueError("use a fresh work directory and output without kb/ or result.json")
    work.mkdir(parents=True,exist_ok=True)
    out.mkdir(parents=True,exist_ok=False)
    manifest,chunks=build(root,out,plan,set(controls))
    manifest.update(tool=VERSION,case_id=case.get("case_id"),case_sha256=filehash(case_path),
                    operations=["inventory","hash","check declared repairs","index extracted segments",
                                "group identical bytes","compare declared versions"])
    if task in controls:
        manifest["task_sha256"]=filehash(task)
    save(out/"inventory.json",manifest)
    save(out/"plan.json",raw_plan)
    lines(out/"index.jsonl", (dict(ref=c["ref"],path=c["path"],loc=c["loc"],text_sha256=sha(c["text"].encode())) for c in chunks))
    lines(work/"text.jsonl",chunks)
    save(work/"state.json",dict(root=str(root),out=str(out),case=str(case_path),
                                controls={str(p):filehash(p) for p in controls},
                                snapshot={str(p):filehash(p) for p in [out/"inventory.json",out/"index.jsonl",out/"plan.json",work/"text.jsonl"]}))
    save(work/"contract.json",dict(case_id=case.get("case_id"),output_contract=case.get("output_contract")))
    emit(dict(case_id=case.get("case_id"),case_fields=list(case),counts=manifest["counts"],
              coverage=manifest["coverage"],segments=len(chunks),duplicates=len(manifest["duplicates"]),
              versions=len(manifest["versions"]),conflicts=len(manifest["conflicts"]),repairs=len(manifest["repairs"]),
              attention=[[r["path"],r["state"]] for r in manifest["files"]
                         if r["state"] not in ("indexed","control","excluded")][:12]))
    run_queries(out,manifest,chunks,plan.get("queries",[]))

class Snapshot:
    def __init__(self,work):
        work=Path(work)
        state=load(work/"state.json")
        self.root=Path(state["root"])
        self.out=Path(state["out"])
        self.controls={Path(p) for p in state["controls"]}
        for p,digest in {**state["controls"],**state["snapshot"]}.items():
            if filehash(Path(p))!=digest:
                raise ValueError("control or index changed; rebuild in fresh directories")
        self.case=load(state["case"])
        self.manifest=load(self.out/"inventory.json")
        self.files={r["path"]:r for r in self.manifest["files"]}
        self.chunks=read_lines(work/"text.jsonl")
        self.refs={c["ref"]:c for c in self.chunks}
        self.raw={}
        self.checked={}
        self.plan=bind(load(self.out/"plan.json"),self.case)
    @classmethod
    def portable(cls,a):
        self=cls.__new__(cls)
        self.root=Path(a.root).resolve()
        self.out=Path(a.output).resolve()/"kb"
        if not self.root.is_dir() or linked(Path(a.root)) or linked(self.out):
            raise ValueError("supply real source and output directories")
        case=Path(a.case) if a.case else self.root/"case.json"
        task=Path(a.task) if a.task else case.parent/"task.md"
        self.manifest=load(self.out/"inventory.json")
        if filehash(case)!=self.manifest["case_sha256"]:
            raise ValueError("case changed")
        if "task_sha256" in self.manifest and filehash(task)!=self.manifest["task_sha256"]:
            raise ValueError("task changed")
        self.case=load(case)
        self.plan=bind(load(self.out/"plan.json"),self.case)
        validate(self.plan)
        self.files={safe(r["path"]):r for r in self.manifest["files"]}
        self.controls={self.root/p for p,r in self.files.items() if r["state"]=="control"}
        self.raw={}
        self.checked={}
        self.chunks=[]
        for name,row in self.files.items():
            if row.get("sha256") and access(self.plan,name)!="in_scope":
                raise ValueError("file outside replay scope")
            if row.get("recovered") and row["recovered"]!="recovered/"+name:
                raise ValueError("unexpected recovery path")
            if not row.get("segments"):
                continue
            info,chunks=extract(self.read(row),row["format"],row["meta"].get("encoding"))
            if info["reader"]!=row["reader"] or len(chunks)!=row["segments"]:
                raise ValueError("extractor or segment count changed: "+name)
            doc=[dict(c,ref=row["doc"]+"."+str(i),path=name) for i,c in enumerate(chunks,1)]
            self.raw[name]=doc
            self.chunks.extend(doc)
        self.refs={c["ref"]:c for c in self.chunks}
        expected=read_lines(self.out/"index.jsonl")
        if expected!=[dict(ref=c["ref"],path=c["path"],loc=c["loc"],text_sha256=sha(c["text"].encode())) for c in self.chunks]:
            raise ValueError("coordinate index changed")
        return self
    def read(self,row):
        name=row["path"]
        restored=row.get("recovered")
        root=self.out if restored else self.root
        p=root/(restored or name)
        if any(linked(x) for x in [p,*p.parents] if x!=root and root in x.parents):
            raise ValueError("link in source path: "+name)
        data=p.read_bytes()
        if sha(data)!=row["sha256"]:
            raise ValueError("source changed: "+name+"; rebuild")
        return data
    def open_doc(self,ref):
        path=self.refs[ref]["path"]
        row=self.files[path]
        if path not in self.raw:
            info,chunks=extract(self.read(row),row["format"],row["meta"].get("encoding"))
            if info["reader"]!=row["reader"] or len(chunks)!=row["segments"]:
                raise ValueError("extractor changed: "+path)
            self.raw[path]=[dict(c,ref=row["doc"]+"."+str(i),path=path)
                            for i,c in enumerate(chunks,1)]
        return row,self.raw[path]
    def cite(self,ref):
        if ref not in self.checked:
            if ref not in self.refs:
                raise ValueError("unknown evidence ref "+str(ref))
            r,doc=self.open_doc(ref)
            c=doc[int(ref.split(".")[1])-1]
            if c!=self.refs[ref]:
                raise ValueError("coordinate or text drift: "+ref)
            m=r["meta"]
            self.checked[ref]=dict(ref=ref,path=r["path"],version=m.get("version","unreported"),
                                   sha256=r["sha256"],loc=c["loc"],quote=c["text"],
                                   **({"copy":"kb/"+r["recovered"]} if r.get("recovered") else {}))
        return self.checked[ref]
    def validate_snapshot(self):
        dirs,now=inventory(self.root,self.plan,self.controls)
        if set(now)!=set(self.files) or {d["path"] for d in dirs}!={d["path"] for d in self.manifest["directories"]}:
            raise ValueError("directory membership changed; rebuild")
        checked=0
        for path,r in self.files.items():
            before=r.get("before",r["state"])
            cur=now[path]
            if r.get("sha256"):
                self.read(r)
                checked+=1
            if cur["state"]=="pending":
                prior_skip=before in ("restricted","missing","control","excluded","link_skipped")
                if (prior_skip and not r.get("read_error")) or (
                    cur["size"]!=r["size"] or cur["mode"]!=r["mode"] or cur["readable"]!=r["readable"]):
                    raise ValueError("file or permission changed: "+path)
            elif cur["state"]!=before:
                raise ValueError("scope changed: "+path)
        return checked

def show(s,refs,around):
    for ref in refs:
        row,doc=s.open_doc(ref)
        center=int(ref.split(".")[1])-1
        emit({"source":row["path"],"sha256":row["sha256"],"meta":row["meta"],"reader":row["reader"],
              "warnings":row["warnings"],"focus":ref,
              "rows":[[r["ref"],r["loc"],r["text"]] for r in doc[max(0,center-around):center+around+1]]})

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(required=True,dest="action")
    b=sub.add_parser("build")
    for name in ("root","work","output"):
        b.add_argument(name)
    for name in ("case","task","plan"):
        b.add_argument("--"+name)
    r=sub.add_parser("replay")
    r.add_argument("root")
    r.add_argument("output")
    r.add_argument("--case")
    r.add_argument("--task")
    r.add_argument("--show",nargs="+")
    for name in ("find","open","finish","verify"):
        p=sub.add_parser(name)
        p.add_argument("work")
        if name=="find":
            p.add_argument("queries",help="JSON file containing a list of queries or one query")
        if name=="open":
            p.add_argument("refs",nargs="+")
            p.add_argument("--around",type=int,default=1,choices=range(0,21))
        if name=="finish":
            p.add_argument("draft")
    a=parser.parse_args()
    if a.action=="build":
        initialize(a)
        return
    if a.action=="replay":
        from proof import verify
        s=Snapshot.portable(a)
        verify(s)
        if a.show:
            show(s,a.show,1)
        return
    s=Snapshot(a.work)
    if a.action=="find":
        q=load(a.queries)
        run_queries(s.out,s.manifest,s.chunks,[q] if isinstance(q,dict) else q)
    elif a.action=="open":
        show(s,a.refs,a.around)
    else:
        from proof import finish,verify
        if a.action=="finish":
            finish(s,load(a.draft))
        else:
            verify(s)

if __name__=="__main__":
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (KeyError,IndexError,ValueError,TypeError,OSError,ImportError) as exc:
        print(type(exc).__name__+": "+str(exc),file=sys.stderr)
        sys.exit(2)
