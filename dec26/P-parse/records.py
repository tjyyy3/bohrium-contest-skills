"""Link physical pages, render a reading copy and audit provenance."""
from collections import Counter
from pathlib import Path
import hashlib
import html
import json
import math
import re


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, data):
    path=Path(path)
    temp=path.with_suffix(path.suffix+".part")
    temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",",":"))+"\n",encoding="utf-8")
    temp.replace(path)


def digest(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda:f.read(262144),b""):
            h.update(chunk)
    return h.hexdigest()


def header(table):
    grid=table["grid"]
    n=max([c["rowspan"] for c in grid["cells"] if c["row"]==1] or [1])
    return [(c["row"],c["col"],c["rowspan"],c["colspan"],c["text"].casefold().strip())
            for c in grid["cells"] if c["row"]<=n]


def link(page,state):
    """Never modify source text to join pages or label a continuation."""
    p=page["page"]
    if state.get("last_page",p-1)!=p-1:
        state.clear()
    state["last_page"]=p
    if len(page["printed_labels"])==1 and page["printed_labels"][0].isdigit():
        label=int(page["printed_labels"][0])
        if "number" in state and state["number"][0]==p-1 and state["number"][1]!=label-1:
            page["issues"].append("printed_page_jump")
        state["number"]=(p,label)
    ordered=page["blocks"][:len(page["reading_order"])]
    first=ordered[0] if ordered else {}
    prev=state.pop("last",None)
    if (prev and prev["kind"] in ("text","abstract_text","reference") and first.get("kind")=="text"
            and not re.search(r"[.!?。！？;；:：)]$",prev["text"].strip())
            and re.match(r"^[a-z\u4e00-\u9fff]",first["text"].strip())):
        first["possible_continuation_of"]=prev["id"]
        page["notes"].append("check_page_join:"+first["id"])
    for left,right in zip(ordered,ordered[1:]):
        if (left["kind"]==right["kind"]=="text" and left["band"]==right["band"]
                and 0<left["column"]<right["column"]
                and not re.search(r"[.!?。！？;；:：)]$",left["text"].strip())
                and re.match(r"^[a-z\u4e00-\u9fff]",right["text"].strip())):
            right["possible_continuation_of"]=left["id"]
            page["notes"].append("check_column_join:"+right["id"])
    for b in ordered:
        if b["kind"]=="abstract_text" and "inline_heading" in b:
            state["section"]="abstract_text"
        if b["kind"]=="keywords":
            state["section"]="text"
        if b["kind"]=="heading":
            stack=state.setdefault("headings",[])
            while stack and stack[-1][0]>=b["level"]:
                stack.pop()
            if stack:
                b["parent"]=stack[-1][1]
            stack.append((b["level"],b["id"]))
            name=re.sub(r"^(?:\d+[.]? +)+","",b["text"]).casefold().strip(" \n:：")
            state["section"]=("reference" if name in {"references","bibliography","参考文献"}
                              else "abstract_text" if name in {"abstract","摘要","摘 要"} else "text")
        elif state.get("headings"):
            b["section"]=state["headings"][-1][1]
        if b["kind"]=="text":
            b["kind"]=state.get("section","text")
        if b["kind"]=="table" and "number" in b:
            old=state.setdefault("tables",{}).get(b["number"])
            if b.get("continued"):
                if (old and old["page"]==p-1 and old["columns"]==b["grid"]["columns"]
                        and old["header"]==header(b) and any(c[-1] for c in header(b))):
                    b["continues"]=old["id"]
                    b["series"]=old["series"]
                else:
                    page["issues"].append("continuation_unconfirmed:"+b["id"])
            state["tables"][b["number"]]=dict(page=p,id=b["id"],columns=b["grid"]["columns"],
                                               header=header(b),series=b.get("series",b["id"]))
    if ordered:
        state["last"]=ordered[-1]
    else:
        state.clear()


def check_page(page):
    errors=[]
    lines=page["lines"]
    blocks=page["blocks"]
    lid=[l["id"] for l in lines]
    bids=[b["id"] for b in blocks]
    if len(lid)!=len(set(lid)) or len(bids)!=len(set(bids)):
        errors.append("duplicate_identifier")
    if Counter(k for b in blocks for k in b["source_ids"])!=Counter(lid):
        errors.append("fragment_ownership")
    if bids!=page["reading_order"]+page["margins"]:
        errors.append("order_index")
    lookup={l["id"]:l for l in lines}
    def valid(b):
        return (len(b)==4 and all(math.isfinite(v) for v in b)
                and -3<=b[0]<=b[2]<=page["width"]+3 and -3<=b[1]<=b[3]<=page["height"]+3)
    for l in lines:
        if not valid(l["bbox"]) or any(not valid(r["bbox"]) for r in l["runs"]):
            errors.append("line_box:"+l["id"])
        if "".join(r["text"] for r in l["runs"])!=l["text"]:
            errors.append("run_text:"+l["id"])
    for b in blocks:
        if b["page"]!=page["page"] or not valid(b["bbox"]):
            errors.append("block_location:"+b["id"])
        if any(k not in lookup for k in b["source_ids"]):
            errors.append("orphan:"+b["id"])
            continue
        if b.get("region") and not valid(b["region"]["bbox"]):
            errors.append("region_box:"+b["id"])
        for r in b.get("math_runs",[])+b.get("inline_runs",[]):
            if r["source_id"] not in b["source_ids"] or not valid(r["bbox"]):
                errors.append("script_location:"+b["id"])
        if "grid" in b:
            grid=b["grid"]
            occupied=[]
            used=[]
            for c in grid["cells"]:
                occupied.extend((i,j) for i in range(c["row"],c["row"]+c["rowspan"])
                                for j in range(c["col"],c["col"]+c["colspan"]))
                used.extend(c["source_ids"])
                if (not valid(c["bbox"]) or c["text"]!="\n".join(lookup.get(k,{}).get("text","")
                                                                  for k in c["source_ids"])):
                    errors.append("cell_evidence:"+b["id"])
            if sorted(occupied)!=[(i+1,j+1) for i in range(grid["rows"]) for j in range(grid["columns"])]:
                errors.append("grid_coverage:"+b["id"])
            if Counter(used+b.get("caption_ids",[]))!=Counter(b["source_ids"]):
                errors.append("cell_ownership:"+b["id"])
        else:
            sep=" " if b["kind"]=="equation" else "\n"
            if b["text"]!=sep.join(lookup[k]["text"] for k in b["source_ids"]):
                errors.append("block_text:"+b["id"])
    return sorted(set(errors))


def summary(a,path):
    count=Counter(b["kind"] for b in a["blocks"])
    return dict(id=a["id"],page=a["page"],label=a["label"],printed_labels=a["printed_labels"],
                width=a["width"],height=a["height"],method=a["method"],file=path,
                issues=a["issues"],notes=a["notes"],fragments=len(a["lines"]),counts=dict(count),
                reading_order=a["reading_order"],margins=a["margins"])


def render_block(b):
    text=html.escape(b["text"],quote=False)
    if b["kind"]=="table":
        grid=b["grid"]
        body=["<table>","<caption>"+html.escape(b.get("caption",""))+"</caption>"]
        for i in range(1,grid["rows"]+1):
            body.append("<tr>")
            for c in grid["cells"]:
                if c["row"]==i:
                    attrs='rowspan="{}" colspan="{}"'.format(c["rowspan"],c["colspan"])
                    body.append("<td "+attrs+">"+html.escape(c["text"]).replace("\n","<br>")+"</td>")
            body.append("</tr>")
        body.append("</table>")
        text="\n".join(body)
        if grid.get("text_state")=="unreadable":
            text="Grid candidate only. Cell values unreadable.\n\n"+text
    elif b["kind"]=="equation":
        parts=[]
        for r in b["math_runs"]:
            tag={"superscript":"sup","subscript":"sub"}.get(r["role"])
            value=html.escape(r["text"],quote=False)
            parts.append("<"+tag+">"+value+"</"+tag+">" if tag else value)
        text="".join(parts)+("  ("+b["number"]+")" if "number" in b else "")
    elif b["kind"]=="heading":
        text="#"*min(b["level"]+2,6)+" "+text
    elif b["kind"]=="image":
        text="Image region only. See the source page."
    link=b.get("continues") or b.get("possible_continuation_of")
    note=(" / "+("continues " if b.get("continues") else "possible continuation of ")+link) if link else ""
    label="{} · {} · col {}{}".format(b["id"],b["kind"],b.get("column","–"),note)
    return "\n"+chr(96)+label+chr(96)+"  \n"+text+"\n"


def reading_copy(f, a, rel):
    f.write("\n## Page {} · [source boxes]({})\n".format(a["page"],Path(rel).name))
    if a["issues"]:
        f.write("\nReview: "+", ".join(a["issues"])+"\n")
    if not a["blocks"]:
        f.write("\nNo readable text recovered.\n")
    for i,b in enumerate(a["blocks"]):
        if i==len(a["reading_order"]):
            f.write("\n### Margins and notes\n")
        f.write(render_block(b))


def checkpoints(out,docs):
    for d in docs:
        for p in d["pages"]:
            if p.get("file") and "reading_order" in p:
                yield load(out/p["file"])


def audit(out,result,raw_files=()):
    errors=[]
    ids=set()
    fragments=blocks=pages=0
    docs=result["documents"]
    for d in docs:
        if d.get("reading_copy") and not (out/d["reading_copy"]).is_file():
            errors.append("missing_reading_copy:"+d["id"])
        if raw_files and d.get("sha256") and not any(digest(f)==d["sha256"] for f in raw_files):
            errors.append("source_changed:"+d["id"])
        nums=[p["page"] for p in d["pages"]]
        if nums!=sorted(set(nums)):
            errors.append("physical_order:"+d["id"])
        if not d["issues"] and d.get("page_count")!=len(nums) and not d.get("selection"):
            errors.append("page_count:"+d["id"])
        for p in d["pages"]:
            if "reading_order" not in p:
                if not p.get("issues"):
                    errors.append("silent_gap:"+p["id"])
                continue
            path=out/p["file"]
            if not path.is_file():
                errors.append("missing_page:"+p["id"])
                continue
            a=load(path)
            clean={k:v for k,v in p.items() if k not in {"preview","sha256"}}
            if summary(a,p["file"])!=clean or digest(path)!=p["sha256"]:
                errors.append("page_index_or_hash:"+p["id"])
            errors.extend(check_page(a))
            if p.get("preview") and not (out/p["preview"]).is_file():
                errors.append("missing_preview:"+p["id"])
            for b in a["blocks"]:
                if b["id"] in ids:
                    errors.append("reused_block:"+b["id"])
                for k in ("parent","section","continues","possible_continuation_of","series"):
                    if k in b and b[k] not in ids:
                        errors.append("broken_link:"+b["id"]+":"+k)
                ids.add(b["id"])
            fragments+=len(a["lines"])
            blocks+=len(a["blocks"])
            pages+=1
    if not errors and result.get("main_result"):
        fresh=structural_index(out,docs)
        for key,value in fresh.items():
            if result["main_result"].get(key)!=value:
                errors.append("main_index:"+key)
    return dict(pages=pages,fragments=fragments,blocks=blocks,errors=errors)


def structural_index(out,docs):
    """Small top-level index. Long text and cell ownership remain in page evidence."""
    items=[]
    links=[]
    for page in checkpoints(out,docs):
        for b in page["blocks"]:
            if b["kind"] in ("title","heading","author_candidate","affiliation_candidate","equation",
                             "table","table_caption","figure","image"):
                item={k:b[k] for k in ("id","page","kind","bbox","number","level","parent","caption",
                                        "region","geometry_notation","continues") if k in b}
                if b["kind"] not in ("table","table_caption","figure","image"):
                    item["text"]=b["text"]
                if "grid" in b:
                    item["grid"]={k:b["grid"][k] for k in ("rows","columns","strategy","text_state")
                                  if k in b["grid"]}
                items.append(item)
            if "possible_continuation_of" in b:
                links.append([b["possible_continuation_of"],b["id"]])
    return dict(structure=items,possible_joins=links)
