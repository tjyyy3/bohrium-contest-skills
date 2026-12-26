"""Evidence-first classification. Only byte equality can collapse copies."""
from collections import defaultdict
import re
import unicodedata as ud

DOI = re.compile(r"(?i)(?<![a-z0-9])10\.\d{4,9}/[-._;()/:a-z0-9+%]+")
YEAR = re.compile(r"(?<!\d)(?:1[5-9]\d{2}|20\d{2})(?!\d)")
EMPTY = {"", "-", "na", "none", "unknown", "null", "不详", "未知", "缺失", "待核", "无", "未提供", "待定", "未记录", "缺", "暂无", "notknown", "notavailable", "unspecified", "tbd", "missing", "notreported"}
REF = re.compile(r"(?i)^\s*(?:\d+\.?\s*)?(?:references|bibliography|works cited|参考文献|引用文献)\s*[:：]?\s*$")
FRONT = re.compile(r"(?i)^(?:\d+\.?\s*)?(?:introduction|background|methods|results|discussion|引言|研究背景|方法|正文)\s*[:：]?(?:\s|$)")
TYPES = {
    "article":r"^(?:published (?:journal )?(?:paper|article|version)|publisher.?s version|version of record|vor\b|journal article|research article|正式版|发表版|已发表|期刊论文|正式发表|正式出版)",
    "preprint":r"^(?:pre[- ]?print\b|arxiv\s*:\s*\d{4}\.\d{4,5}|(?:bio|med)rxiv preprint|预印本)",
    "revision":r"^(?:revis(?:ed|ion)\b|accepted manuscript|author accepted manuscript|erratum\b|corrigendum\b|修订|勘误|更正稿|录用稿|作者接受稿)",
    "supplement":r"^(?:supplement(?:ary|al)?(?:\s+(?:information|data|material[s]?|file[s]?|appendix))?(?:\s+for)?\b|supporting information\b|补充材料|增补材料|补充信息|附录[一二\dA-Z]?\b)",
    "thesis":r"^(?:(?:ph\.?\s?d\.?|doctoral|master.?s?|graduate)\s+(?:degree )?(?:thesis|dissertation)|thesis\b|dissertation\b|(?:硕士|博士|本科)(?:学位|毕业)?论文|学位论文)",
    "conference":r"^(?:(?:in\s+)?proceedings of\b|conference (?:paper|abstract|proceedings|presentation)|会议论文|会议摘要)",
    "dataset":r"^(?:dataset\b|data set\b|raw data\b|数据集|原始数据)",
    "note":r"^(?:curation note|administrative (?:note|record|memo)|library memo|catalog(?:ue)? record|version (?:log|note)|管理说明|整理说明|版本说明|馆藏记录|维护记录|管理记录|工作单|readme\b)"
}


def norm(s):
    return ud.normalize("NFKC",str(s)).casefold().strip()


def key(s):
    return "".join(c for c in norm(s) if c.isalnum())


def words(s):
    return [a.strip() for a in re.split(r"[;；,，、|\n]",s) if a.strip()]


def fieldmap(rules):
    return {key(alias):field for field,names in rules["fields"].items() for alias in [field]+names.split("|")}


def splitfield(s, fields):
    # Markdown, YAML-like labels, RIS and simple BibTeX fields.
    t = re.sub(r"^[#>*\s-]+","",s.replace("**","")).strip().strip("|")
    p = re.match(r"^([^=:：|]{1,40}?)\s*(?:[:：=|]|\s+-\s+)\s*(.+)$",t)
    if p and key(p[1]) in fields:
        return fields[key(p[1])],p[2].strip().rstrip(",").strip('{}" |')
    return "",t


def values(field, value):
    if key(value) in EMPTY:
        return []
    if field in {"doi","parent_doi"}:
        found=[]
        for m in DOI.findall(norm(value)):
            m=m.rstrip(",.;:/")
            while m and m.endswith(")") and m.count(")")>m.count("("):
                m=m[:-1]
            if m.split("/",1)[-1]:
                found.append(m)
        return found
    if field=="year":
        return YEAR.findall(value)
    return [value]


def ref(at, text, rule, source=None, focus=""):
    start=max(0,norm(text).find(norm(focus))-55) if focus else 0
    item={"at":at,"quote":text[start:start+225],"rule":rule}
    if source:
        item["source"]=source
    return item


def detect(t, rules):
    v=norm(t)
    return {k for k,rx in TYPES.items() if re.search(rx,v,re.I)} | {
        k for k,a in rules["role_aliases"].items() if v in map(norm,a)}


def marker(v,rules):
    roles=detect(v,rules)
    if re.fullmatch(r"(?i)(?:version of record|publisher.?s version|vor|author accepted manuscript)\.?",v):
        return roles
    if re.fullmatch(r"(?i)(?:revision|version|editorial|archive|administrative)\s+(?:notes?|history|log)",v):
        return {"note"}
    # A descriptive title starting with a genre word is weak evidence.
    if re.search(r"(?i)\b(?:in|of|as|versus|about|analysis|review|forensics|versus)\b|(?:研究|分析|概述|综述|的应用)",v):
        roles={r for r in roles if r in {"conference","note"} or
               (r=="supplement" and re.search(r"(?i)\bfor\b",v))}
    if "supplement" in roles and len(v.split())>4 and " for " not in norm(v):
        roles.remove("supplement")
    return roles


def analyze(doc, rules, supplements=()):
    fields=fieldmap(rules)
    proposals=defaultdict(list)
    evidence=defaultdict(list)
    issues=list(doc["flags"])
    votes=defaultdict(list)
    topics=defaultdict(list)
    weak=defaultdict(list)
    started=False
    def add(f,v,proof):
        if len(v)>1200:
            issues.append("oversize:"+f)
            return
        vals=values(f,v)
        if not vals and key(v) not in EMPTY and f in {"doi","year","parent_doi"}:
            issues.append("invalid:"+f)
            weak[f].append({"value":v[:180],"proof":proof})
        for val in vals:
            if not any(norm(a)==norm(val) for a,_ in proposals[f]):
                proposals[f].append((val,proof))

    def vote(t,proof):
        for role in detect(t,rules):
            votes[role].append(proof)

    lines=doc["lines"]
    if not doc["table"] and "multi_record" not in issues:
        expanded=[]
        for loc,text in lines[:180]:
            # Keep the physical locator. Split only fully labeled subfields.
            parts=re.split(r"\s+[|｜]\s+|[;；]\s*(?=[^;；:：]{1,22}[:：])",text)
            if len(parts)>1 and all(splitfield(x,fields)[0] for x in parts):
                expanded.extend((loc,x) for x in parts)
            else:
                expanded.append((loc,text))
        lines=expanded
    note_header=bool(lines and "note" in marker(lines[0][1].lstrip("# "),rules))
    if doc["table"]:
        header={key(x) for x in re.split(r"[,\t|]",lines[0][1])}
        is_catalog=bool({"path","id","doi"} & {fields.get(x) for x in header}) and sum(x in fields for x in header)>=2
        votes["note" if is_catalog else "dataset"].append(ref(*lines[0],"catalog_header" if is_catalog else "structured_rows"))
    if doc["format"] in {"bib","ris"}:
        issues.append("reference_record_only")
    if "multi_record" in issues and lines:
        votes["note"].append(ref(*lines[0],"collection"))
    for n,(at,s) in enumerate(lines[:180]):
        if doc["table"] or "multi_record" in issues or "bad_text" in issues:
            break
        if at.startswith("pdf-info:"):
            f,v=splitfield(s,fields)
            if f:
                weak[f].append({"value":v[:180],"proof":ref(at,s,"file_property")})
            continue
        f,v=splitfield(s,fields)
        if note_header and n>0 and f not in {"access","id","alias","source"}:
            if f:
                weak[f].append({"value":v[:180],"proof":ref(at,s,"mentioned_in_note")})
            continue
        if REF.fullmatch(v) or re.match(r"(?i)^(?:references|参考文献)[:：]",s):
            break
        if FRONT.match(s) or f=="abstract" or re.match(r"(?i)^(?:abstract|摘要)(?:\s|$)",v) or n>55:
            started=True
        if f in {"type","version","abstract","keywords","title","author","year","doi","journal","venue",
                 "id","parent_title","parent_doi","source","alias","access"}:
            if started and f not in {"keywords","abstract"}:
                continue
            proof=ref(at,s,"labeled:"+f)
            if f=="abstract":
                topics[f].append((v,proof))
                continue
            if f in {"doi","parent_doi"} and re.fullmatch(r"(?i)(?:https?://(?:dx\.)?doi.org/)?10\.\d{4,9}/",v) and n+1<len(lines):
                loc,tail=lines[n+1]
                if re.fullmatch(r"(?i)[-.()a-z0-9_+%/]{2,160}",tail) and not REF.match(tail):
                    proof.update(continued_at=loc,continuation=tail)
                    v+=tail
            if key(v) in EMPTY:
                continue
            add(f,v,proof)
            if f in {"version","type"}:
                vote(v,proof)
            if f=="parent_title":
                votes["supplement"].append(proof)
            if f=="journal":
                votes["article"].append(proof)
            if f in {"keywords","title"}:
                topics[f].append((v,proof))
        elif not started and n<15:
            proof=ref(at,s,"front_matter")
            if len(v)<=180 and not re.search(r"(?i)\b(?:is not|not a|versus|about|analysis of)\b|并非|不是|研究综述",v):
                if n<5 or re.match(r"(?i)^(?:arxiv|(?:in )?proceedings|硕士|博士)",v):
                    markers=marker(v,rules)
                    for role in markers:
                        votes[role].append(proof)
                    if markers & {"revision","preprint","article"} and not re.match(r"(?i)^arxiv:",v) and len(v)<60:
                        add("version",v,proof)
                if re.match(r"(?i)^(?:https?://(?:dx\.)?doi.org/|10\.\d{4,9}/)",v):
                    add("doi",v,proof)
                imprint=re.fullmatch(r"([^\d]{3,95})\s+\d{1,4}(?:\(\d+\))?\s*\(((?:19|20)\d\d)\)\s*[\dA-Za-z][-–\w]*",v)
                if imprint and doc["format"]=="pdf" and 1<=n<=5 and any(
                        DOI.search(x) for _,x in lines[:8]):
                    proof=ref(at,s,"imprint_with_doi")
                    add("journal",imprint[1].strip(),proof)
                    add("year",imprint[2],proof)
                    votes["article"].append(proof)
                if re.match(r"(?i)^arxiv:\s*\d{4}\.\d+",v):
                    add("version",v,proof)
                if re.match(r"(?i)^(?:in )?proceedings of ",v):
                    add("venue",v,proof)
                    if YEAR.search(v):
                        add("year",v,proof)
                if re.match(r"(?i)^@(article|inproceedings|phdthesis|mastersthesis)\s*[{(]",v):
                    role={"article":"article","inproceedings":"conference","phdthesis":"thesis","mastersthesis":"thesis"}[norm(v).split("{")[0].split("(")[0].strip("@ ")]
                    votes[role].append(proof)
            if n==0 and len(v)<=220 and v and not detect(v,rules):
                if s.startswith("# "):
                    add("title",v,proof)
                    topics["title"].append((v,proof))
                else:
                    weak["title"].append({"value":v,"proof":proof})
    for f,v,proof in supplements:
        if key(v) in EMPTY:
            continue
        add(f,v,proof)
        if f=="journal" and not votes:
            votes["article"].append(proof)
        if f in {"version","type"}:
            vote(v,proof)
        if f in {"title","keywords","abstract"}:
            topics[f].append((v,proof))
    meta={}
    for f,entries in proposals.items():
        if not entries:
            continue
        if len(entries)>1 and f=="author" and any(p["rule"]=="catalog" for _,p in entries):
            issues.append("conflict:author")
            weak[f].extend({"value":v,"proof":p} for v,p in entries)
        elif len(entries)>1 and f not in {"author","keywords","alias"}:
            issues.append("conflict:"+f)
            weak[f].extend({"value":v,"proof":p} for v,p in entries)
        else:
            meta[f]="; ".join(v for v,_ in entries)
            evidence[f].extend(p for _,p in entries)
    for f in ("title","author","year","journal","doi","version"):
        meta.setdefault(f,"")
    if meta["title"] and not any(i=="conflict:title" for i in issues):
        weak.pop("title",None)
    if "conflict:doi" in issues and len(votes)==1 and "article" in votes and all(x["rule"]!="labeled:type" for x in votes["article"]):
        issues.append("verify_identity")
    return finish(meta,topics,evidence,votes,weak,issues,rules)


def match_alias(text, alias):
    text,alias=norm(text),norm(alias)
    if not alias:
        return False
    expr=(r"(?<![a-z0-9])" if alias[0].isascii() else "")+re.escape(alias)+(r"(?![a-z0-9])" if alias[-1].isascii() else "")
    for m in re.finditer(expr,text):
        if re.match(r"(?:[- ]free\b|[- ]less\b|除外|以外)",text[m.end():]):
            continue
        if not re.search(r"(?:\bno\b|\bnot\b|\bwithout\b|\bexcluding\b|未采用|非|没有|未使用|不含)(?:\s+\w+){0,2}\s*$",text[max(0,m.start()-32):m.start()]):
            return True
    return False


def finish(meta,topics,evidence,votes,weak,issues,rules):
    # Content roles are exclusive. Thematic tags can coexist.
    if len(votes)==1:
        role=next(iter(votes))
        evidence["role"]=votes[role][:4]
        level="high" if any(p["rule"] in {"labeled:type","labeled:version","structured_rows"} for p in votes[role]) or len(votes[role])>=2 else "medium"
    else:
        role,level="unknown","low"
        issues.append("conflict:role" if votes else "insufficient_role")
    tags={}
    entries=defaultdict(list)
    for row in rules["topics"]:
        tag=row["tag"]
        for field,items in topics.items():
            if any(i=="conflict:"+field for i in issues):
                continue
            for v,p in items:
                hits=[a for a in row["aliases"] if match_alias(v,a)]
                if hits:
                    entries[tag].append((field,hits,p))
    for tag,matches in entries.items():
        if not any(f in {"title","keywords"} for f,_,_ in matches):
            weak["tags"].append({"value":tag,"proof":matches[0][2],"why":"abstract_only"})
            continue
        tags[tag]=[{**p,"match":hits[0]} for f,hits,p in matches[:3]]
    for group in rules.get("exclusive_tags",[]):
        if len(set(group) & set(tags))>1:
            issues.append("conflict:tags")
            for tag in sorted(set(group) & set(tags)):
                weak["tags"].append({"value":tag,"proof":tags.pop(tag)[0],"why":"exclusive"})
    for kw in words(meta.get("keywords","")):
        if re.match(r"(?i)^(?:no |without |non[- ]|not |非|未使用|不含|无)",kw):
            continue
        if len(kw)<=36 and key(kw) not in EMPTY and not any(
                norm(a) in norm(kw) for row in rules["topics"] for a in row["aliases"]):
            if any(kw in p["quote"] for p in evidence["keywords"]):
                tags["keyword/"+norm(kw)]=[p for p in evidence["keywords"] if kw in p["quote"]][:1]
    if len(tags)>rules["max_tags"]:
        issues.append("tag_limit")
    chosen=list(tags)[:rules["max_tags"]]
    for tag in chosen:
        evidence["tag:"+tag]=tags[tag]
    return {"role":role,"confidence":level,"tags":chosen,"metadata":meta,
            "evidence":dict(evidence),"candidates":dict(weak),"role_votes":dict(votes),
            "issues":sorted(set(issues))}
