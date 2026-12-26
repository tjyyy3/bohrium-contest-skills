"""Managed outputs, source inventory and verified copy operations."""
from pathlib import Path
import json
import os
import shutil
import stat
import tempfile
from reader import READER, digest, extract


def json_str(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(",",":"))


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,mode="w",encoding="utf-8",newline="",delete=False) as tmp:
        tmp.write(text)
    Path(tmp.name).replace(path)


def save(path,obj):
    atomic(path,json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+"\n")


def rows(path):
    if not path.exists():
        return []
    return [json.loads(s) for s in path.read_text(encoding="utf8").split("\n") if s.strip()]


def inside(root,name):
    if not isinstance(name,str) or not name or "\\" in name or "\x00" in name:
        raise ValueError("invalid relative path")
    bits=name.split("/")
    if any(x in {"",".",".."} or ":" in x for x in bits):
        raise ValueError("unsafe relative path")
    target=root
    for part in bits:
        target=target/part
        if target.is_symlink() or getattr(target,"is_junction",lambda:False)():
            raise ValueError("linked path")
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("outside root")
    return target


def separate(*dirs):
    for i,a in enumerate(dirs):
        for b in dirs[i+1:]:
            if a.resolve().is_relative_to(b.resolve()) or b.resolve().is_relative_to(a.resolve()):
                raise ValueError("input, output, cache and restore directories must be disjoint")


def journal(out,event):
    path=inside(out,"actions.jsonl")
    with path.open("a",encoding="utf8",newline="\n") as f:
        f.write(json_str(event)+"\n")
        f.flush()


def copy_new(src,dst,sha):
    if dst.exists():
        return "reused" if dst.is_file() and digest(dst)==sha else "target_conflict"
    if not src.is_file() or digest(src)!=sha:
        return "source_changed"
    dst.parent.mkdir(parents=True,exist_ok=True)
    # Never truncate another file. A partial destination is a visible conflict.
    with src.open("rb") as a,dst.open("xb") as b:
        shutil.copyfileobj(a,b,1024*1024)
    return "created" if digest(dst)==sha else "copy_mismatch"


def snapshot(root,holds,excluded):
    listing={}
    directories=[]
    def scan(folder):
        rel=folder.relative_to(root).as_posix()
        info={"path":rel}
        directories.append(info)
        try:
            info.update(mode=stat.filemode(folder.stat().st_mode),state="listed")
            children=sorted(folder.iterdir(),key=lambda p:p.name)
        except OSError as exc:
            info.update(state="not_listed",error=type(exc).__name__)
            return
        for p in children:
            path=p.relative_to(root).as_posix()
            item={"path":path,"sha256":"","mode":"","bytes":None,"read":"pending"}
            try:
                st=p.lstat()
                item.update(mode=stat.filemode(st.st_mode),bytes=st.st_size)
                if path in excluded:
                    item["read"]="control"
                elif path in holds:
                    item["read"]="withheld"
                elif stat.S_ISLNK(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400:
                    item["read"]="link_skipped"
                elif stat.S_ISDIR(st.st_mode):
                    scan(p)
                    continue
                elif not stat.S_ISREG(st.st_mode):
                    item["read"]="not_regular"
                else:
                    item["sha256"]=digest(inside(root,path))
                    item["read"]="hashed"
            except (OSError,ValueError) as exc:
                item["read"]="denied" if isinstance(exc,PermissionError) else "scan_failed:"+type(exc).__name__
            listing[path]=item
    scan(root)
    return listing,directories


def cache_path(work,row):
    import hashlib
    ext=Path(row["path"]).suffix.lower()
    key=hashlib.sha256((READER+"|"+ext).encode()).hexdigest()[:12]
    return inside(work,"cache/"+row["sha256"]+"-"+key+".json")


def material(root,work,item,refresh):
    cache=cache_path(work,item)
    if cache.exists() and not refresh:
        doc=read(cache)
        if doc.get("sha256")==item["sha256"] and doc.get("reader")==READER:
            return doc,True
    doc=extract(inside(root,item["path"]))
    doc.update(sha256=item["sha256"],reader=READER)
    if not any(x.startswith(("denied","timeout","read_failed","pdf_tool_missing","page_failed")) for x in doc["flags"]):
        atomic(cache,json_str(doc))
    return doc,False


def ownership(out):
    owned={}
    for e in rows(inside(out,"actions.jsonl")):
        dst=e.get("target","")
        if e["action"] in {"created","recovered"}:
            owned[dst]=e["sha256"]
        elif e["action"]=="withdrawn":
            owned.pop(dst,None)
    return owned


def undo(out,apply):
    owned=ownership(out)
    report=[]
    for name,sha in sorted(owned.items()):
        if not name.startswith("library/"):
            raise ValueError("not a managed path")
        path=inside(out,name)
        state="absent" if not path.exists() else (
            "eligible" if path.is_file() and digest(path)==sha else "modified_kept")
        report.append({"target":name,"sha256":sha,"action":state})
    if apply:
        for event in report:
            if event["action"]!="eligible":
                continue
            path=inside(out,event["target"])
            if digest(path)==event["sha256"]:
                path.unlink()
                event["action"]="withdrawn"
                journal(out,event)
            else:
                event["action"]="modified_kept"
        save(out/"withdrawal.json",report)
    return report


def recover(root,out,records,selected,restore=None):
    if restore:
        separate(root,restore)
        if restore.is_symlink() or out.resolve().is_relative_to(restore.resolve()):
            raise ValueError("choose a separate restore directory")
        if restore.resolve().is_relative_to(out.resolve()):
            sub=restore.resolve().relative_to(out.resolve())
            if not sub.parts or sub.parts[0].casefold()=="library":
                raise ValueError("restore outside the managed library")
            inside(out,sub.as_posix())
    separate(root,out)
    events=[]
    for r in records:
        if selected and r["path"] not in selected:
            continue
        if not r["target"] or not r["eligible"]:
            if selected:
                events.append({"path":r["path"],"action":"not_eligible"})
            continue
        e={"path":r["path"],"sha256":r["sha256"],"target":r["target"]}
        events.append(e)
        try:
            lib=inside(out,r["target"])
            if restore:
                src=lib
                dst=inside(restore,r["path"])
            else:
                src=inside(root,r["path"])
                dst=lib
                if not dst.exists() and (not src.is_file() or digest(src)!=r["sha256"]):
                    src=next((inside(root,s["path"]) for s in records
                              if s["sha256"]==r["sha256"] and s["eligible"]
                              and inside(root,s["path"]).is_file() and digest(inside(root,s["path"]))==r["sha256"]),src)
                    e["used_source"]=src.relative_to(root).as_posix()
            state=copy_new(src,dst,r["sha256"])
            if state=="created":
                state="restored" if restore else "recovered"
            e["action"]=state
        except (OSError,ValueError) as exc:
            e["action"]="failed:"+type(exc).__name__
        journal(out,e)
    for name in sorted(set(selected)-{e["path"] for e in events}):
        events.append({"path":name,"action":"unknown_path"})
    save(out/"recovery.json",events)
    return events
