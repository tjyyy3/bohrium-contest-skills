"""Inventory, non-destructive repair and path-preserving evidence index."""
from collections import defaultdict, Counter
import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
import stat
from datetime import datetime, timezone

from readers import extract, FORMATS

def sha(data):
    return hashlib.sha256(data).hexdigest()

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    temp = path.with_suffix(path.suffix+".writing")
    temp.write_bytes((json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode())
    temp.replace(path)

def read_lines(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]

def lines(path, rows):
    with open(path,"w",encoding="utf-8",newline="\n") as out:
        for row in rows:
            out.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+"\n")

def safe(rel):
    if not isinstance(rel,str) or not rel or "\\" in rel or ":" in rel or rel.startswith("/") or any(
            f in ("",".","..") for f in rel.split("/")):
        raise ValueError("use exact POSIX relative file paths: "+repr(rel))
    return rel

def under(path,base):
    return path==base or path.startswith(base+"/")

def linked(p):
    return p.is_symlink() or (hasattr(p,"is_junction") and p.is_junction())

def pointer(obj,p):
    if p=="":
        return obj
    if not isinstance(p,str) or not p.startswith("/"):
        raise ValueError("use JSON Pointer e.g. /answers/0")
    for part in p[1:].split("/"):
        key=part.replace("~1","/").replace("~0","~")
        if isinstance(obj,list):
            if not re.fullmatch("0|[1-9][0-9]*",key):
                raise ValueError("bad array index: "+p)
            key=int(key)
        obj=obj[key]
    return obj

def bind(plan,case):
    """Explicitly map caller-selected case fields. Never guess control fields or permissions."""
    if not isinstance(plan,dict):
        raise ValueError("plan must be an object")
    bound=plan.copy()
    rules=bound.pop("bind",{})
    if not isinstance(rules,dict) or set(rules)-{"files","queries"}:
        raise ValueError("bind supports files or queries")
    for kind,rule in rules.items():
        if set(rule)!={"at","map"}:
            raise ValueError("binding needs at and map")
        data=pointer(case,rule["at"])
        if not isinstance(data,(dict,list)):
            raise ValueError("bind.at must select an array or object")
        records={}
        for key,row in (data.items() if isinstance(data,dict) else enumerate(data)):
            fields={dest:(str(key) if src=="@key" else pointer(row,src))
                    for dest,src in rule["map"].items()}
            name=safe(fields.pop("path")) if kind=="files" else str(fields["id"])
            if name in records:
                raise ValueError("duplicate mapping: "+name)
            if kind=="queries":
                fields["id"]=name
            else:
                fields.setdefault("source","case.json#"+rule["at"]+"/"+str(key).replace("~","~0").replace("/","~1"))
            records[name]=fields
        if kind=="files":
            patches=bound.get("files",{})
            for name,patch in patches.items():
                original=records.setdefault(name,{})
                if original.get("access")=="deny" and patch.get("access","deny")!="deny":
                    raise ValueError("cannot override restricted record "+name)
                original.update(patch)
            bound[kind]=records
        else:
            for patch in bound.get("queries",[]):
                records.setdefault(patch["id"],{}).update(patch)
            bound[kind]=list(records.values())
    return bound

def collisions(rows,versions):
    identifiers=defaultdict(list)
    aliases=defaultdict(list)
    warnings=[]
    for r in rows:
        m=r["meta"]
        if "id" in m:
            ident=(str(m["id"]),str(m.get("version","?")))
            identifiers[ident].append(r)
        for label in m.get("aliases",[]):
            aliases[label].append(r)
    def report(index,kind):
        for key,entries in index.items():
            if len(entries)>1 and (len({r.get("sha256") for r in entries})>1 or not entries[0].get("sha256")):
                warnings.append(dict(issue=kind,key=key,paths=[r["path"] for r in entries]))
    report(identifiers,"same identifier and version; verify scope and bytes")
    report(aliases,"ambiguous alias; disambiguate before use")
    graph=defaultdict(set)
    for v in versions:
        graph[v["old"]].add(v["new"])
        if v["source"]=="unverified" or v.get("comparison")=="unavailable":
            warnings.append(dict(issue="unverified or incomplete replacement",old=v["old"],new=v["new"]))
    for old in graph:
        todo=list(graph[old])
        visited=set()
        while todo:
            item=todo.pop()
            if item==old:
                warnings.append(dict(issue="replacement cycle",path=old))
                break
            if item not in visited:
                visited.add(item)
                todo.extend(graph.get(item,()))
    return warnings

def validate(plan):
    allowed={"files","only","deny","queries","max_mib","links"}
    if not isinstance(plan,dict) or set(plan)-allowed:
        raise ValueError("unknown plan fields; allowed "+str(sorted(allowed)))
    if "only" in plan and not plan["only"]:
        raise ValueError("empty only; give a nonempty scope")
    for key in ("deny","only"):
        if key in plan and not isinstance(plan[key],list):
            raise ValueError(key+" must be a list")
        for name in plan.get(key,[]):
            safe(name)
    if not isinstance(plan.get("files",{}),dict):
        raise ValueError("files must map paths to metadata")
    for name,m in plan.get("files",{}).items():
        safe(name)
        if not isinstance(m,dict) or m.get("access","read") not in ("read","deny"):
            raise ValueError("use metadata objects; access read or deny")
        if not isinstance(m.get("aliases",[]),list) or not all(isinstance(x,str) and x for x in m.get("aliases",[])):
            raise ValueError("aliases must be a list of names")
        if "sha256" in m and (not isinstance(m["sha256"],str) or not re.fullmatch("[0-9A-Fa-f]{64}",m["sha256"])):
            raise ValueError("expected full hex SHA-256 in "+name)
        if m.get("restore_from"):
            safe(m["restore_from"])
        if not isinstance(m.get("replaces",[]),list):
            raise ValueError("replaces must be a list of old paths")
        for old in m.get("replaces",[]):
            safe(old)
    if not isinstance(plan.get("max_mib",64),int) or plan.get("max_mib",64)<1:
        raise ValueError("max_mib must be a positive integer")

def access(plan,rel):
    if any(under(rel,p) for p in plan.get("deny",[])):
        return "restricted"
    if plan.get("files",{}).get(rel,{}).get("access")=="deny":
        return "restricted"
    if "only" in plan and not any(under(rel,p) or under(p,rel) for p in plan["only"]):
        return "excluded"
    return "in_scope"

def inventory(root, plan, controls):
    found = {}
    dirs = []
    def visit(path):
        name = "." if path==root else path.relative_to(root).as_posix()
        row = {"path":name}
        try:
            flag = access(plan,name) if name!="." else "in_scope"
            if flag!="in_scope" or path in controls:
                row.update(state="control" if path in controls else flag)
            elif linked(path):
                row.update(state="link_skipped")
            else:
                st = path.stat()
                row.update(mode=stat.filemode(st.st_mode), readable=os.access(path,os.R_OK),
                           size=st.st_size,mtime_utc=datetime.fromtimestamp(st.st_mtime,timezone.utc).isoformat())
                if stat.S_ISDIR(st.st_mode):
                    children = sorted(path.iterdir(),key=lambda p:p.name)
                    dirs.append(dict(row,state="listed",entries=len(children)))
                    for child in children:
                        visit(child)
                    return
                row.update(state="pending" if stat.S_ISREG(st.st_mode) else "special_skipped")
        except PermissionError:
            row.update(state="restricted")
        except FileNotFoundError:
            row.update(state="missing")
        except OSError as e:
            row.update(state="io_error",error=type(e).__name__)
        found[name]=row
    visit(root)
    for rel in plan.get("files",{}):
        if rel not in found:
            parent = next((r["state"] for r in found.values() if under(rel,r["path"])),None)
            flag=access(plan,rel)
            state = flag if flag!="in_scope" else parent if parent in ("restricted","link_skipped","excluded","io_error","control") else "missing"
            if any(d["path"]==rel for d in dirs):
                state="expected_file_got_directory"
            found[rel]=dict(path=rel,state=state)
    return dirs,found

HELP = {
 "restricted":"obtain authorized read access or approved extract",
 "missing":"request original or supply authorized same-hash donor",
 "link_skipped":"request in-scope regular file; links not followed",
 "special_skipped":"supply regular file", "too_large":"split with mapping or raise max_mib",
 "io_error":"check local path and retry","mismatch":"verify independent digest and version",
 "unsupported":"supply authorized text derivative with provenance",
 "parse_error":"inspect format, encoding, encryption or dependency; retry",
 "empty":"inspect scan or empty content; render/OCR with authorization",
 "partial":"inspect reader warnings and missing regions",
 "expected_file_got_directory":"correct file mapping"
}
def build(root,out,plan,controls):
    validate(plan)
    dirs,found = inventory(root,plan,controls)
    rows=[]
    by_path={}
    cache={}
    limit = plan.get("max_mib",64)*1024**2
    def read(row,data):
        rel=row["path"]
        m=row["meta"]
        ext=row["format"]
        row["sha256"]=sha(data)
        if m.get("sha256") and row["sha256"]!=m["sha256"].lower():
            row.update(state="mismatch")
            return
        if ext not in FORMATS:
            row.update(state="unsupported")
            return
        key=(row["sha256"],ext,m.get("encoding"))
        try:
            if key not in cache:
                cache[key]=extract(data,ext,m.get("encoding"))
            inf,chunks=cache[key]
        except Exception as e:
            row.update(state="parse_error",error=type(e).__name__+": "+str(e)[:180])
            return
        row.update(inf,segments=len(chunks),
                   state="empty" if not chunks else "partial" if inf["warnings"] else "indexed")
        by_path[rel]=[dict(chunk,ref=row["doc"]+"."+str(i),path=rel)
                      for i,chunk in enumerate(chunks,1)]
    for i,(rel,row) in enumerate(sorted(found.items()),1):
        m=plan.get("files",{}).get(rel,{})
        row.update(doc=f"D{i:03d}",meta=m,format=m.get("format",PurePosixPath(rel).suffix.lstrip(".")).lower())
        rows.append(row)
        if row["state"]!="pending":
            continue
        if row["size"]>limit:
            row.update(state="too_large")
            continue
        try:
            read(row,(root/rel).read_bytes())
        except PermissionError:
            row.update(state="restricted",read_error="PermissionError")
        except OSError as e:
            row.update(state="io_error",error=type(e).__name__)
    repairs=[]
    for row in rows:
        m=row["meta"]
        donor=m.get("restore_from")
        if not donor:
            continue
        target=row["path"]
        source=found.get(donor,{})
        action=dict(path=target,donor=donor,before=row["state"],operation="copy_to_new_tree")
        repairs.append(action)
        if row["state"]!="missing":
            action.update(state="skipped",reason="only missing paths are eligible")
        elif not m.get("sha256") or not m.get("source"):
            action.update(state="blocked",reason="need registered sha256 and provenance")
        elif not source.get("sha256") or source.get("recovered") or source["state"]=="mismatch" or source["sha256"]!=m["sha256"].lower():
            action.update(state="blocked",reason="no authorized matching donor")
        else:
            rel="recovered/"+target
            dest=out/rel
            try:
                data=(root/donor).read_bytes()
                if sha(data)!=source["sha256"]:
                    raise ValueError("donor changed")
                dest.parent.mkdir(parents=True,exist_ok=True)
                with dest.open("xb") as f:
                    f.write(data)
                restored=dest.read_bytes()
                if sha(restored)!=source["sha256"]:
                    raise ValueError("copy verification failed")
                row.update(recovered=rel,size=len(data),before="missing")
                read(row,restored)
                action.update(state="verified_copy",output="kb/"+rel,sha256=sha(restored),index=row["state"])
            except (OSError, ValueError) as e:
                action.update(state="failed",reason=type(e).__name__)
    hashes=defaultdict(list)
    for row in rows:
        if row.get("sha256"):
            hashes[row["sha256"]].append(row["path"])
        if row["state"] in HELP:
            row["next"]=HELP[row["state"]]
    versions=[]
    for row in rows:
        new=row["path"]
        for old in row["meta"].get("replaces",[]):
            edge=dict(old=old,new=new,relation="declared_replacement",
                      source=row["meta"].get("source","unverified"))
            versions.append(edge)
            if old==new or not (by_path.get(old) and by_path.get(new)):
                edge["comparison"]="unavailable"
                continue
            def diff(a,b):
                other=Counter(c["text"] for c in by_path[b])
                ids=[]
                for c in by_path[a]:
                    if other[c["text"]]:
                        other[c["text"]]-=1
                    else:
                        ids.append(c["ref"])
                return dict(count=len(ids),sample=ids[:5])
            edge.update(removed=diff(old,new),added=diff(new,old),
                        identical_bytes=found[old]["sha256"]==row["sha256"])
    chunks=[c for r in rows for c in by_path.get(r["path"],[])]
    counts=dict(Counter(r["state"] for r in rows))
    result = dict(directories=dirs,files=rows,counts=counts,segments=len(chunks),
                  scope={k:plan[k] for k in ("only","deny","max_mib") if k in plan},
                  duplicates=[{"sha256":h,"paths":p} for h,p in hashes.items() if len(p)>1],
                  versions=versions,conflicts=collisions(rows,versions),declared_links=plan.get("links",[]),repairs=repairs,
                  coverage="empty" if not chunks else "partial" if any(s in HELP for s in counts) or
                  any(a["state"]!="verified_copy" for a in repairs) else "indexed")
    return result,chunks
