"""Evidence-preserving joins, identity resolution and declared lineage."""
import difflib
import posixpath
import re
from collections import defaultdict
from pathlib import PurePosixPath
from urllib.parse import unquote

from readers import canonical

FIELDS = {
    "path": "path file filename relative_path filepath relpath source_path local_path library_path original_path file_name stored_path physical_path material_path document_path rel_path file_relpath source_file local_file full_path relative_file 文件名 路径 相对路径 文件路径 文件",
    "doc_id":"doc_id document_id document_key id file_id item_id doc_key source_id paper_id record_id material_id material_key docid 文档编号 编号 文档id 资料编号",
    "aliases":"aliases alias alias_name alias_path alias_id alias_file alias_filename alternative_names alt_name aka nickname 别名 曾用名",
    "title":"title 标题 题名 题目",
    "author":"author authors creator 作者",
    "year":"year publication_year pub_year 年份 出版年",
    "access":"access acl access_scope permission permissions rights visibility 权限 访问范围 访问权限",
    "retention":"retention keep_until retention_policy retain_until 保管期限 保存期限",
    "source":"source provenance source_url url origin 来源 源地址",
    "project":"project project_id project_code 项目 项目号",
    "instrument":"instrument device 仪器 仪器型号",
    "version":"version revision release ver 版本 版次",
    "family":"family family_id series collection_id work_id group_id 系列 版本组",
    "supersedes":"supersedes replaces previous previous_id parent_id previous_version 替代 前版",
    "from":"from old old_path old_id old_file predecessor earlier from_id from_path older_id previous_doc_id 原版 旧 旧版",
    "to":"to new new_path new_id new_file successor later to_id to_path newer_id next_doc_id 新 新版",
    "target":"target target_id target_doc_id target_path canonical_path canonical canonical_id canonical_doc_id canonical_file canonical_file_path primary_path maps_to alias_of 指向 正本 目标",
    "expected_sha256":"expected_sha256 sha256 sha_256 checksum 哈希",
    "doi":"doi",
    "scope":"scope relation change_type kind 性质 范围",
    "reason":"reason change changes note description change_note version_note administrative_note 说明 备注 变更",
}
MAPPING = {canonical(s):key for key,names in FIELDS.items() for s in names.split()}
SINGULAR = set("doc_id title year access retention instrument version family project doi expected_sha256".split())


def norm(ref):
    ref = str(ref).strip().strip("'\"").replace("\\","/")
    return ref[2:] if ref.startswith("./") else ref


def flatten(value):
    if isinstance(value,list):
        for elem in value:
            yield from flatten(elem)
    elif isinstance(value,(str,int,float)) and str(value).strip():
        yield str(value).strip()


def parts(value):
    for s in flatten(value):
        for v in re.split(r"[|;；、]",s):
            if v.strip():
                yield v.strip()


def get_lookup(rows):
    lookup = defaultdict(set)
    for path, item in rows.items():
        for ref in [path, PurePosixPath(path).name, item["key"],item.get("sha256",""),
                    *item["metadata"].get("doc_id",[]),*item["metadata"].get("aliases",[])]:
            if ref:
                lookup[norm(ref)].add(path)
    return lookup


def find(ref, lookup):
    key = norm(ref)
    exact = lookup.get(key,set())
    if exact:
        return sorted(exact)
    return sorted({s for k, values in lookup.items() if k.casefold()==key.casefold() for s in values})


def signature(text):
    return re.sub(r"\s+", " ", "\n".join(t for _,t in text)).strip()


def compare(old, new):
    a,b = [line for _,line in old],[line for _,line in new]
    if not a or not b:
        return {"mode":"bytes_only"}
    if max(len(a),len(b))>5000 or max(sum(map(len,a)),sum(map(len,b)))>250000:
        return {"mode":"text_diff_limit"}
    removed,added = [], []
    for op,i,j,k,l in difflib.SequenceMatcher(None,a,b).get_opcodes():
        if op in ("replace","delete"):
            removed.extend(old[i:j])
        if op in ("replace","insert"):
            added.extend(new[k:l])
    def preview(items):
        return [[key,line[:300]] for key,line in items[:6]]
    return {"mode":"indexed_lines","removed":len(removed),"added":len(added),
            "old_examples":preview(removed),"new_examples":preview(added)}


def reconcile(rows, texts, facts, tables, links, rules, issue):
    mapping = MAPPING.copy()
    mapping.update({canonical(k):v for k,v in rules.get("columns",{}).items()})
    mapping.update({canonical(k):k for k in rules.get("fields",[])})
    wanted = set(mapping.values())
    edges, redirects, table_notes, waiting = [], [], [], []
    absent = []

    prefix=norm(rules.get("strip_prefix","")).rstrip("/")
    def local_ref(ref):
        value=norm(ref)
        if prefix and value.startswith(prefix+"/"):
            return value[len(prefix)+1:]
        return value

    def add(path, key, val, loc):
        item = rows[path]
        for x in (parts(val) if key=="aliases" else flatten(val)):
            if x not in item["metadata"].setdefault(key,[]):
                item["metadata"][key].append(x)
            rec = {"value":x,"at":loc}
            if rec not in item["evidence"].setdefault(key,[]):
                item["evidence"][key].append(rec)

    for path, fields in facts.items():
        for name,val,loc in fields:
            key = mapping.get(canonical(name),name)
            if key in wanted or key.startswith("reference_") or key=="doi_mention":
                add(path,key,val,f"{path}#{loc}")
    lookup = get_lookup(rows)

    def normalize_row(raw):
        fields = {}
        for name,val in raw.items():
            if not name or val in (None,""):
                continue
            if canonical(name) in {"metadata","fields","properties","元数据"} and isinstance(val,dict):
                for field,value in normalize_row(val).items():
                    if field in fields and fields[field]!=value:
                        fields[field]=[fields[field],value]
                    else:
                        fields[field]=value
                continue
            key = mapping.get(canonical(name),str(name))
            if key in fields and fields[key]!=val:
                fields[key] = [fields[key],val]
            else:
                fields[key] = val
        return fields

    def attach(path,fields,loc):
        for k,val in fields.items():
            if k not in ("path","target","from","to"):
                add(path,k,val,loc)

    for src, records in tables.items():
        if src in rules.get("ignore_tables",[]):
            continue
        if "tables" in rules and src not in rules["tables"] and not src.startswith("@"):
            continue
        for point, raw in records:
            if not isinstance(raw,dict):
                continue
            loc = f"{src}#{point}"
            overrides=rules.get("table_columns",{}).get(src,{})
            f = normalize_row({overrides.get(k,k):v for k,v in raw.items()})
            if (src.startswith("@") and point=="$" and any(k in raw for k in ("output_contract","case_id"))):
                continue
            value = lambda name: next(flatten(f.get(name)),"")
            if value("from") and value("to"):
                if re.search("rename|别名|改名|alias",value("scope"),re.I):
                    redirects.append((value("from"),value("to"),loc))
                elif value("scope").lower() in ("move","copy","link","reference"):
                    table_notes.append({"at":loc,"relation":value("scope"),"from":value("from"),"to":value("to")})
                elif (value("scope") or value("reason") or re.search(r"(?i)version|admin|change|history|revision|版本|修订",src+point)
                      or any(canonical(k) in {"old","new","oldid","newid","oldpath","newpath","旧版","新版"} for k in raw)):
                    edges.append((value("from"),value("to"),loc,value("scope") or "declared transition",value("reason")))
                else:
                    table_notes.append(dict(at=loc,relation="unclassified",old=value("from"),new=value("to")))
                    issue("unclassified_relation",loc,"confirm relation type")
                continue
            if value("target") and (value("aliases") or value("path")):
                for alias in parts(f.get("aliases",f.get("path"))):
                    redirects.append((alias,value("target"),loc))
                continue
            if value("path"):
                paths=list(dict.fromkeys(local_ref(p) for p in flatten(f["path"])))
                qualified=[p for p in paths if "/" in p]
                if len(qualified)==1 and all(p in {qualified[0],PurePosixPath(qualified[0]).name} for p in paths):
                    paths=qualified
                if len(paths)!=1:
                    issue("anchor_ambiguous",loc,"multiple path columns",paths)
                    continue
                path = paths[0]
                local = posixpath.normpath(posixpath.join(posixpath.dirname(src),path))
                candidates = sorted({n for n in (path,local) if n in rows})
                if not candidates:
                    candidates = find(path,lookup)
                if len(candidates)!=1:
                    issue("anchor_missing" if not candidates else "anchor_ambiguous",loc, path,candidates)
                    if not candidates:
                        meta={k:list(flatten(v)) for k,v in f.items() if k!="path"}
                        absent.append(dict(path=path,at=loc,metadata=meta))
                    continue
                attach(candidates[0],f,loc)
            elif value("doc_id") and len(f)>1:
                explicit=any(canonical(k)!="id" and mapping.get(canonical(k))=="doc_id" for k in raw)
                if (src!="@case" and explicit) or any(k in f for k in wanted-{"doc_id"}):
                    waiting.append((value("doc_id"),f,loc))
    lookup = get_lookup(rows)
    for ref,f,loc in waiting:
        targets = find(ref,lookup)
        if len(targets)==1:
            attach(targets[0],f,loc)
        else:
            issue("id_missing" if not targets else "id_ambiguous",loc,ref,targets)

    # Explicit declarations in human notes. Preserve unsupported prose for manual review.
    for path, lines in texts.items():
        if path in rows and rows[path]["format"] not in {"md","markdown","txt","rst","log","org"}:
            continue
        for pos,t in lines:
            loc = f"{path}#{pos}"
            t = t.lstrip("-* ").replace(chr(96),"")
            m = re.match(r"(?i)^(?:alias|别名)[:： ]+\s*(.+?)\s*(?:=|->|→|=>)\s*(.+?)\s*$",t)
            if m:
                redirects.append((*m.groups(),loc))
                continue
            m = re.match(r"(?i)^(.{1,180}?)\s+(?:supersedes|replaces|取代|替代)\s+(.{1,180})$",t)
            if m:
                edges.append((m[2],m[1],loc,"note",t))
                continue
            m = re.match(r"(?i)^(?:(?:version|update|revision|版本|修订)[:：]\s*)?(.{1,180}?)\s*(?:->|→|=>)\s*(.{1,180}?)(?:\s+[|;；]\s*(.*))?$",t)
            if m:
                edges.append((m[1],m[2],loc,"note",m[3] or t))
    lookup = get_lookup(rows)
    # Walk declared targets to their physical anchors before adding any aliases.
    mapping_edges = defaultdict(set)
    for alias,target,loc in redirects:
        mapping_edges[norm(alias)].add(local_ref(target))
    alias_log = []
    for alias,target,loc in redirects:
        stack=[norm(alias)]
        reached=set()
        targets=set()
        while stack:
            node=stack.pop()
            if node in reached:
                continue
            reached.add(node)
            targets.update(find(node,lookup))
            stack.extend(mapping_edges.get(node,set()))
        matched=sorted(targets)
        # A missing target cannot be proved by the alias itself.
        if len(reached)==1 or (len(matched)==1 and not any(find(x,lookup) for x in reached-{norm(alias)})):
            matched=[]
        alias_log.append(dict(alias=alias,target=target,at=loc,matches=matched))
        if len(matched)!=1:
            issue("alias_missing" if not matched else "alias_ambiguous",loc,target,matched)
        else:
            add(matched[0],"aliases",alias,loc)
    lookup=get_lookup(rows)

    seen = set()
    for path,item in rows.items():
        meta = item["metadata"]
        for name,values in meta.items():
            if len(values)>1 and name in SINGULAR:
                issue("field_conflict",path,name,values)
            if name in {"doc_id","aliases"}:
                for ref in values:
                    if len(find(ref,lookup))>1 and ref not in seen:
                        seen.add(ref)
                        issue("identity_collision",path,ref,find(ref,lookup))
        for key in rules.get("required",[]):
            if not meta.get(key):
                issue("field_missing",path,key)
        for rec in item["evidence"].get("supersedes",[]):
            for ref in parts(rec["value"]):
                edges.append((ref,path,rec["at"],"supersedes",""))
        for digest in meta.get("expected_sha256",[]):
            if digest.lower().removeprefix("sha256:")!=item["sha256"]:
                issue("source_hash_mismatch",path,digest,find(digest.lower(),lookup))
        item["access_status"] = "declared" if len(meta.get("access",[]))==1 else "unconfirmed"
        item["source_status"] = "declared_unverified" if meta.get("source") else "local_only"

    versions = []
    graph = defaultdict(set)
    for a,b,loc,scope,reason in edges:
        src,dst=find(local_ref(a),lookup),find(local_ref(b),lookup)
        edge = dict(old=a,new=b,at=loc,scope=scope,reason=reason,
                    old_paths=src,new_paths=dst,status="unresolved")
        versions.append(edge)
        if len(src)!=1 or len(dst)!=1 or src==dst:
            issue("version_unresolved",loc,f"{a} -> {b}",src+dst)
            continue
        left,right = src[0],dst[0]
        graph[left].add(right)
        before,after = rows[left],rows[right]
        edge.update(status="declared",old_sha256=before["sha256"],new_sha256=after["sha256"],
                    same_bytes=before["sha256"]==after["sha256"],
                    delta=compare(texts[left],texts[right]))
        if before["mtime_ns"]>after["mtime_ns"]:
            edge["time_warning"]="target older by filesystem mtime"
    for edge in versions:
        if edge["status"]!="declared":
            continue
        start = edge["old_paths"][0]
        todo,visited = [edge["new_paths"][0]], set()
        while todo:
            key = todo.pop()
            if key in visited:
                continue
            visited.add(key)
            todo.extend(graph.get(key,set()))
        if start in visited or len(graph[start])>1:
            edge["status"]="cycle" if start in visited else "branch"
            issue("version_"+edge["status"],edge["at"],start)
        elif edge["new_paths"][0] not in graph:
            edge["terminal_in_notes"]=True

    # Construct paths only where direction is explicit and the component has one beginning and one end.
    chains=[]
    undirected=defaultdict(set)
    parents=defaultdict(set)
    for old,targets in graph.items():
        for new in targets:
            parents[new].add(old)
            undirected[old].add(new)
            undirected[new].add(old)
    visited=set()
    for first in sorted(undirected):
        if first in visited:
            continue
        stack=[first]
        segment=set()
        while stack:
            path=stack.pop()
            if path not in segment:
                segment.add(path)
                stack.extend(undirected[path]-segment)
        visited.update(segment)
        roots=[p for p in segment if p not in parents]
        if len(roots)!=1 or any(len(graph.get(p,()))>1 or len(parents[p])>1 for p in segment):
            chains.append(dict(status="review",members=sorted(segment)))
            if any(len(parents[p])>1 for p in segment):
                issue("version_merge",first,"multiple predecessors",sorted(segment))
            continue
        order=[roots[0]]
        while graph.get(order[-1]):
            order.append(next(iter(graph[order[-1]])))
        chains.append(dict(status="declared_only",order=order,last_in_notes=order[-1]))

    audited = []
    for src,refs in links.items():
        for pos,target in refs:
            ref=unquote(target).split("#")[0]
            if not ref or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:",ref):
                audited.append(dict(at=src+"#"+pos,target=target,status="external_or_fragment_unchecked"))
                continue
            guess=posixpath.normpath(posixpath.join(posixpath.dirname(src),ref))
            match=[guess] if guess in rows else find(ref,lookup)
            state="local" if guess in rows else "candidate" if len(match)==1 else "unresolved"
            audited.append(dict(at=src+"#"+pos,target=target,status=state,candidates=match))
            if state!="local":
                issue("link_"+state,src+"#"+pos,target,match)
    return dict(versions=versions,chains=chains,alias_map=alias_log,links=audited,other_relations=table_notes,missing_records=absent)
