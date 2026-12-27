"""Local snapshots, independent member verification, and copy-out recovery."""
import hashlib
import json
import os
import re
import stat
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from relations import find, get_lookup

CHUNK = 1024 * 1024


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, value):
    with path.open("w",encoding="utf-8",newline="\n") as f:
        json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.write("\n")


def digest(stream):
    h=hashlib.sha256()
    for part in iter(lambda:stream.read(CHUNK), b""):
        h.update(part)
    return h.hexdigest()


def sha(file):
    with file.open("rb") as f:
        return digest(f)


def is_link_info(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,"st_file_attributes",0)&0x400)


def link(path):
    return is_link_info(path.lstat())


def separate(one,two):
    a,b=one.resolve(),two.resolve()
    if a.is_relative_to(b) or b.is_relative_to(a):
        raise ValueError("source and destination must be disjoint")


def fresh(path):
    if path.is_symlink() or (path.exists() and (link(path) or any(path.iterdir()))):
        raise ValueError("use a new or empty output directory")
    path.mkdir(mode=0o700,parents=True,exist_ok=True)


def member(base,name):
    if not isinstance(name,str) or not name or "\\" in name or name.startswith("/") or any(
        part in {"",".",".."} or (os.name=="nt" and (":" in part or part.endswith((" ","."))))
        for part in name.split("/")
    ):
        raise ValueError("unsafe relative path")
    # Each segment is a single relative component. Check the existing prefix
    # without following links, including junctions. New suffixes have no children.
    part = base
    existing = True
    for segment in name.split("/"):
        part=part/segment
        if existing:
            try:
                info=part.lstat()
            except FileNotFoundError:
                existing=False
            else:
                if is_link_info(info):
                    raise ValueError("linked path")
    return part


def scan(root, issue, exclude=()):
    files, dirs = {}, []
    pending = [root]
    while pending:
        src=pending.pop()
        rel=src.relative_to(root).as_posix()
        if rel in exclude:
            issue("excluded",rel,"out of scope by explicit path")
            continue
        try:
            s=src.lstat()
            if is_link_info(s):
                issue("skipped_link",rel,"link/reparse point")
                continue
            attrs = dict(path=rel,mode=oct(stat.S_IMODE(s.st_mode)),mtime_ns=s.st_mtime_ns,
                         mtime_utc=datetime.fromtimestamp(s.st_mtime,timezone.utc).isoformat(),
                         os_read=os.access(src,os.R_OK),os_write=os.access(src,os.W_OK))
            attrs["platform"]=os.name
            if os.name=="posix":
                attrs.update(uid=s.st_uid,gid=s.st_gid,os_execute=os.access(src,os.X_OK))
            deny=os.name=="posix" and (not s.st_mode & 0o444 or (stat.S_ISDIR(s.st_mode) and not s.st_mode & 0o111))
            if stat.S_ISDIR(s.st_mode):
                dirs.append(attrs)
                if deny:
                    issue("directory_denied",rel,"no read or traverse bit")
                    continue
                try:
                    entries=sorted(src.iterdir(),key=lambda p:p.name,reverse=True)
                except OSError as exc:
                    issue("directory_denied",rel,type(exc).__name__)
                    continue
                attrs["entries"]=len(entries)
                pending.extend(entries)
            elif not stat.S_ISREG(s.st_mode):
                issue("skipped_special",rel,"not a regular file")
            elif deny:
                issue("file_denied",rel,"no read bit", [attrs])
            elif "\\" in rel:
                issue("skipped_path",rel,"nonportable backslash in POSIX name")
            else:
                try:
                    value=sha(src)
                except PermissionError:
                    issue("file_denied",rel,"PermissionError",[attrs])
                    continue
                files[rel]=dict(**attrs,key="f-"+hashlib.sha256(rel.encode()).hexdigest()[:16],
                                bytes=s.st_size,sha256=value,metadata={},evidence={},state="inventoried")
        except (OSError,UnicodeError,ValueError,OverflowError) as exc:
            issue("scan_failed",rel,type(exc).__name__)
    return files, dirs


def copy_verified(stream,target,expected):
    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    # Only a file created here may be removed after an interrupted copy.
    with target.open("xb") as f:
        try:
            for part in iter(lambda:stream.read(CHUNK), b""):
                f.write(part)
            f.close()
            if sha(target)!=expected:
                raise ValueError("sha256 mismatch")
        except BaseException:
            f.close()
            target.unlink(missing_ok=True)
            raise


def safe_label(v):
    v=re.sub(r'[\x00-\x1f<>:"/\\|?*]',"_",str(v)).strip(" .")
    if not v:
        return "_unknown"
    if re.match(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)",v):
        v="_"+v
    if len(v.encode("utf-8"))>180:
        v=v[:28]+"_"+hashlib.sha256(v.encode()).hexdigest()[:12]+v[-8:]
    return v


def arrange(root,out,rows,rules,issue):
    import string
    template=rules.get("layout","{parent}/{name}")
    fields=[name for _,name,fmt,conv in string.Formatter().parse(template) if name is not None]
    if (not fields or any(not re.fullmatch(r"[\w-]+",k) for k in fields)
        or template.startswith("/") or any(p in {".",".."} for p in template.split("/"))):
        raise ValueError("use relative layout and simple field names")
    seen, used, actions = {}, set(), []
    for path,item in rows.items():
        meta=item["metadata"]
        src=PurePosixPath(path)
        params={k:safe_label(v[0]) for k,v in meta.items() if len(v)==1}
        params.update(name=safe_label(src.name),stem=safe_label(src.stem),ext=src.suffix.lstrip("."),
                      parent="/".join(map(safe_label,src.parts[:-1])),format=safe_label(item["format"]),
                      key=item["key"],sha256=item["sha256"])
        for k in fields:
            if k not in params:
                issue("layout_unknown",path,k)
                params[k]="_unknown"
        name="library/"+"/".join(safe_label(x) for x in template.format(**params).split("/") if x)
        if len(str(out/name))>238 and os.name=="nt":
            name=f"library/_long/{item['key']}{src.suffix[:12]}"
            issue("path_shortened",path,name)
        event=dict(action="copy",source=path,sha256=item["sha256"],utc=now())
        if name.casefold() in used:
            name=str(PurePosixPath(name).with_name(f"{item['key']}_{safe_label(src.name)}"))
            event["collision"]="appended path key"
        group=(item["sha256"],item["mode"],item.get("uid"),item.get("gid"),
               tuple(meta.get("access",[])),tuple(meta.get("retention",[])))
        if len(meta.get("access",[]))>1 or len(meta.get("retention",[]))>1:
            group=(*group,path)
        try:
            if rules.get("dedupe") and group in seen:
                name=seen[group]
                if sha(member(out,name))!=item["sha256"] or sha(member(root,path))!=item["sha256"]:
                    raise ValueError("source or canonical copy changed")
                event["action"]="reuse_verified"
            else:
                with member(root,path).open("rb") as stream:
                    copy_verified(stream,member(out,name),item["sha256"])
                seen[group]=name
                used.add(name.casefold())
            item.update(stored=name,state="verified",copy_mode=oct(stat.S_IMODE(member(out,name).stat().st_mode)))
            event.update(state="verified",target=name)
        except (OSError,ValueError) as exc:
            item["state"]="copy_failed"
            event.update(state="failed",error=type(exc).__name__,errno=getattr(exc,"errno",0))
            issue("copy_failed",path,str(event.get("errno"))+" "+type(exc).__name__)
        actions.append(event)
    return actions


def seal(out,rows,artifacts,archive):
    files={p:sha(out/p) for p in artifacts}
    info=dict(created=now(),files=files)
    if archive:
        bundle=out/"archive.zip"
        with zipfile.ZipFile(bundle,"x",zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
            for name in sorted(set(files)|{r["stored"] for r in rows.values() if "stored" in r}):
                z.write(member(out,name),name)
        info["archive_sha256"]=sha(bundle)
    write(out/"seal.json",info)


def manifest(base):
    info=load(member(base,"seal.json"))
    expected=info["files"]["manifest.json"]
    try:
        path=member(base,"manifest.json")
        if sha(path)==expected:
            return load(path),"manifest.json"
    except (OSError,ValueError):
        pass
    with zipfile.ZipFile(member(base,"archive.zip")) as z:
        raw=z.read("manifest.json")
        if hashlib.sha256(raw).hexdigest()!=expected:
            raise ValueError("both manifest copies invalid")
        return json.loads(raw),"archive.zip!manifest.json"


def verify(base,source=None,anchor=None):
    failures=[]
    count={"library":0,"archive":0,"artifacts":0,"source":0}
    def check(side,name,expected,read,origins=()):
        try:
            got=read()
            if got==expected:
                count[side]+=1
                return
        except Exception as exc:
            got="unreadable:"+type(exc).__name__
        failures.append(dict(side=side,path=name,expected=expected,actual=got,originals=list(origins)))
    try:
        seal_path=member(base,"seal.json")
        if anchor and sha(seal_path)!=anchor.lower():
            return dict(status="failed",checked=count,failures=[dict(side="anchor",path="seal.json",
                        expected=anchor,actual=sha(seal_path))],utc=now())
        info=load(seal_path)
        for name,h in info["files"].items():
            check("artifacts",name,h,lambda:sha(member(base,name)))
        data,via=manifest(base)
        expected_files={}
        refs={}
        for item in data["files"]:
            path=item["path"]
            if source:
                check("source",path,item["sha256"],lambda:sha(member(source,path)))
            if item["state"]!="verified":
                failures.append(dict(side="library",path=path,actual="not_copied"))
                continue
            name=item["stored"]
            expected_files[name]=item["sha256"]
            refs.setdefault(name,[]).append(path)
        for name,h in expected_files.items():
            check("library",name,h,lambda:sha(member(base,name)),refs[name])
        library=base/"library"
        if library.exists() and not link(library):
            def report(error):
                failures.append(dict(side="library",path="library/",actual=type(error).__name__))
            for parent,subdirs,names in os.walk(library,followlinks=False,onerror=report):
                for sub in list(subdirs):
                    p=Path(parent)/sub
                    if link(p):
                        subdirs.remove(sub)
                        failures.append(dict(side="library",path=p.relative_to(base).as_posix(),actual="unexpected link"))
                for filename in names:
                    extra=(Path(parent)/filename).relative_to(base).as_posix()
                    if extra not in expected_files:
                        failures.append(dict(side="library",path=extra,actual="not in manifest"))
        if "archive_sha256" in info:
            archive=member(base,"archive.zip")
            check("artifacts","archive.zip",info["archive_sha256"],lambda:sha(archive))
            with zipfile.ZipFile(archive) as z:
                expected={**expected_files,**info["files"]}
                names=z.namelist()
                if set(names)!=set(expected) or len(names)!=len(expected):
                    failures.append(dict(side="archive",path="archive.zip",actual="member set differs",
                                         extra=sorted(set(names)-set(expected)),missing=sorted(set(expected)-set(names))))
                for name,h in expected.items():
                    def read_member():
                        with z.open(name) as f:
                            return digest(f)
                    check("archive",name,h,read_member,refs.get(name,[]))
    except Exception as exc:
        failures.append(dict(side="snapshot",path="seal/manifest/archive",actual=type(exc).__name__))
    return dict(status="failed" if failures else "ok",checked=count,failures=failures,utc=now())


def recover_one(base,dest,path,item,source,prefer,rows,declared):
    # An observed hash describes the ingested bytes. A register may name other bytes.
    hashes={h.lower().removeprefix("sha256:").strip() for h in item["metadata"].get("expected_sha256",[])}
    observed=item.get("sha256","")
    event=dict(path=path,status="failed",observed_sha256=observed,sha256=observed,attempts=[])
    if hashes:
        event["registered"]=sorted(hashes)
    if declared:
        if len(hashes)!=1 or not re.fullmatch("[a-f0-9]{64}",next(iter(hashes))):
            event["status"]="missing_or_conflicting_digest"
            return event
        expected=next(iter(hashes))
        event["sha256"]=expected
        candidates=[r for r in rows.values() if r["sha256"]==expected]
        candidates.sort(key=lambda r:r["path"]!=path)
        if not candidates:
            event["status"]="no_verified_candidate"
            return event
    else:
        if not observed:
            event["status"]="absent_source"
            return event
        expected=observed
        candidates=[item]
        if hashes and hashes!={observed}:
            event["warning"]="observed bytes disagree with register; use --expected to seek known bytes"
    for origin in candidates:
        if origin["path"]!=path:
            rights=("access","retention")
            if any(set(item["metadata"].get(k,[]))!=set(origin["metadata"].get(k,[])) for k in rights):
                event["attempts"].append(dict(origin=origin["path"],error="policy_differs"))
                continue
        choices=[prefer,"archive" if prefer=="library" else "library"]
        if source:
            choices.append("source")
        for side in choices:
            try:
                target=member(dest,"files/"+path)
                if side=="archive":
                    with zipfile.ZipFile(member(base,"archive.zip")) as z,z.open(origin["stored"]) as stream:
                        copy_verified(stream,target,expected)
                else:
                    src=member(source,origin["path"]) if side=="source" else member(base,origin["stored"])
                    with src.open("rb") as stream:
                        copy_verified(stream,target,expected)
                event.update(status="verified",via=side,origin=origin["path"],output="files/"+path)
                return event
            except Exception as exc:
                error=str(exc) if isinstance(exc,ValueError) else type(exc).__name__
                event["attempts"].append({"via":side,"origin":origin["path"],"error":error})
    return event


def restore(base,dest,refs,prefer="library",source=None,control=False,declared=False):
    if not dest.resolve().is_relative_to(base.resolve()/"recovered"):
        separate(base,dest)
    if source:
        separate(source,dest)
    data,via=manifest(base)
    if declared and not refs:
        raise ValueError("select registered paths or identifiers with --expected")
    fresh(dest)
    rows={r["path"]:r for r in data["files"]}
    choices=dict(rows)
    conflicts=set()
    if declared:
        for missing in data.get("missing_records",[]):
            path=missing["path"]
            if path in choices:
                conflicts.add(path)
                continue
            choices[path]={**missing,"key":"missing:"+path}
    lookup=get_lookup(choices)
    events, selected = [], []
    if not refs:
        selected=list(rows)
    for ref in refs:
        hits=[ref[5:]] if ref.startswith("path:") and ref[5:] in choices else find(ref,lookup)
        if len(hits)==1 and hits[0] not in conflicts:
            if hits[0] not in selected:
                selected.extend(hits)
        else:
            events.append(dict(request=ref,status="ambiguous" if hits else "missing",candidates=hits))
    if not refs:
        for folder in data["directories"]:
            name=folder["path"]
            if name!="." and "entries" in folder:
                try:
                    member(dest/"files",name).mkdir(parents=True,exist_ok=True,mode=0o700)
                except (OSError,ValueError) as exc:
                    events.append(dict(path=name,status="mkdir_failed",error=type(exc).__name__))
    for path in selected:
        events.append(recover_one(base,dest,path,choices[path],source,prefer,rows,declared))
    if control:
        for name,h in load(member(base,"seal.json"))["files"].items():
            try:
                with zipfile.ZipFile(member(base,"archive.zip")) as z,z.open(name) as stream:
                    copy_verified(stream,member(dest,"reports/"+name),h)
                events.append(dict(path=name,status="verified",via="archive",output="reports/"+name,sha256=h))
            except Exception as exc:
                events.append(dict(path=name,status="failed",error=type(exc).__name__))
        # Include the supplied local seal so a recovered index can be queried independently.
        seal_path=member(base,"seal.json")
        with seal_path.open("rb") as stream:
            copy_verified(stream,member(dest,"reports/seal.json"),sha(seal_path))
    count=sum(e["status"]=="verified" for e in events)
    result=dict(case_id=data["case_id"],status="ok" if count and count==len(events) else "partial" if count else "failed",
                manifest=via,utc=now(),verified=count,events=events,unscanned=data["unscanned"],
                scope="register" if declared else "observed bytes")
    if result["status"]=="ok" and ((not refs and result["unscanned"]) or any(e.get("warning") for e in events)):
        result["status"]="partial"
    write(dest/"recovery.json",result)
    return result
