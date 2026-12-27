"""Local synthetic regression only. Compare the very same generated pages with and without geometry."""
from argparse import ArgumentParser
from itertools import combinations
from pathlib import Path
from collections import Counter
import json
from source import fitz
from records import audit,checkpoints,load

# Only from the original teaching example in demo.py, in its drawn column order.
GROUPS=[
    "Lime Amber Quartz Reeds Wind Cedar",
    "Slate Blue Silver Dune Coral Green",
    "Birch Foam Ripples Pine Gravel Pebbles Kelp Shells Sand",
]


def inversions(text):
    wrong=total=0
    for group in GROUPS:
        words=group.split()
        if any(text.count(word)!=1 for word in words):
            raise ValueError("Missing or repeated anchor. Use demo.py paper.pdf only.")
        for a,b in combinations(words,2):
            wrong+=int(text.index(a)>text.index(b))
            total+=1
    return dict(inversions=wrong,within_group_pairs=total)


def inspect_narrow(pages):
    """Test geometric isolation, including the mirror layout. No value matching is used."""
    if len(pages)!=2:
        raise ValueError("Use narrow.pdf from demo.py --extra")
    for a in pages:
        tables=[b for b in a["blocks"] if "grid" in b]
        prose="\\n".join(b["text"] for b in a["blocks"] if b["kind"]=="text")
        if len(tables)!=1:
            raise ValueError("Expected one candidate in this teaching layout")
        grid=tables[0]["grid"]
        positions=[prose.find(f"Channel {i:02d}") for i in range(1,17)]
        other=prose.find("Shore 01")
        located=(min(positions)>=0 and positions==sorted(positions) and other>=0
                 and (positions[0]<other)==(a["page"]==2))
        ok=(located and len(grid["cells"])==9 and grid["columns"]==grid["rows"]==3
            and "Channel" not in tables[0]["text"])
        print("page",a["page"],"cells",len(grid["cells"]),"adjacent lines",prose.count("Channel "),
              "column isolation",ok)
        if not ok:
            raise SystemExit("Inspect the narrow table and the adjacent log.")


def main():
    ap=ArgumentParser(description=__doc__)
    ap.add_argument("pdf",type=Path)
    ap.add_argument("output",type=Path)
    ap.add_argument("--narrow",action="store_true",help="check the mirrored narrow-table example")
    args=ap.parse_args()
    if not fitz:
        raise SystemExit("The synthetic comparison requires PyMuPDF. See README.md.")
    r=load(args.output/"result.json")
    proof=audit(args.output,r,[args.pdf])
    if proof["errors"] or len(r["documents"])!=1:
        raise ValueError(proof)
    pages=list(checkpoints(args.output,r["documents"]))
    if args.narrow:
        inspect_narrow(pages)
        return
    with fitz.open(args.pdf) as doc:
        raw=inversions("\n".join(p.get_text("text",sort=False) for p in doc))
        sorted_raw=inversions("\n".join(p.get_text("text",sort=True) for p in doc))
        # Compare multisets independently of the layout order, preserving the page dimension.
        exact=[]
        cell_match=[]
        for p,a in zip(doc,pages):
            original=p.get_text("dict",flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)
            native=["".join(s["text"] for s in l["spans"]) for b in original["blocks"] for l in b.get("lines",[])]
            for b in a["blocks"]:
                for c in b.get("grid",{}).get("cells",[]):
                    cell_match.append(p.get_textbox(c["bbox"]).strip()==c["text"])
            exact.append(Counter(t for t in native if t.strip())==Counter(l["text"] for l in a["lines"]))
    ordered=[b for p in pages for b in p["blocks"] if b["id"] in p["reading_order"]]
    new=inversions("\n".join(b["text"] for b in ordered))
    tables=[b for b in ordered if b["kind"]=="table"]
    equations=[b for b in ordered if b["kind"]=="equation"]
    figures=[b for b in ordered if b["kind"]=="figure"]
    cells=[c for t in tables for c in t["grid"]["cells"]]
    result=dict(version=fitz.VersionBind,native=raw,sorted=sorted_raw,ordered=new,
                page_text_match=exact,cells_re_read_from_pdf=sum(cell_match),audit=proof,grid_cells=len(cells),
                row_spans=sum(c["rowspan"]>1 for c in cells),column_spans=sum(c["colspan"]>1 for c in cells),
                continuation_links=sum("continues" in t for t in tables),
                possible_page_joins=sum("possible_continuation_of" in b for b in ordered),
                figure_regions=sum("region" in b for b in figures),
                equations_with_both_scripts=sum({"subscript","superscript"}<={v["role"] for v in e["math_runs"]} for e in equations),
                separated_margins=sum(len(a["margins"]) for a in pages))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if (new["inversions"] or exact!=[True,True] or len(cells)!=20 or sum(cell_match)!=20 or
        any(not result[k] for k in ("row_spans","column_spans","continuation_links",
                                     "possible_page_joins","figure_regions","equations_with_both_scripts"))):
        raise SystemExit("Synthetic regression: inspect the page evidence.")


if __name__=="__main__":
    main()
