"""Build original, deliberately interleaved pages. No PDF or font is shipped."""
from pathlib import Path
import argparse
import json

try:
    import pymupdf as pdf
except ImportError:
    try:
        import fitz as pdf
    except ImportError:
        raise SystemExit("The synthetic demo requires PyMuPDF. See README.md.")

FONT = pdf.Font("cjk")  # Droid Sans Fallback, supplied by MuPDF
INK = (0.09, 0.16, 0.22)
SEA = (0.03, 0.36, 0.38)


def canvas(doc):
    p = doc.new_page(width=600, height=800)
    p.insert_font(fontname="Open", fontbuffer=FONT.buffer)
    return p


def put(p, x, y, s, size=11, width=520, color=INK, center=False):
    length = FONT.text_length(s, fontsize=size)
    if center:
        x -= length / 2
    if not (x >= 0 and x + length <= 600 and length <= width):
        raise ValueError((s, length, width))
    p.insert_text((x, y), s, fontname="Open", fontsize=size, color=color)


def folio(page, n):
    put(page, 40, 28, "ESTUARY NOTES    /    Field methods", 8, color=SEA)
    page.draw_line((40, 36), (560, 36), color=SEA, width=.4)
    put(page, 300, 777, str(n), 9, center=True)


def columns(p, y, sections, size, step):
    gap = 28
    width = (520 - gap * (len(sections) - 1)) / len(sections)
    # Right column goes into the file first, not last.
    for j in range(max(map(len, sections))):
        for i in reversed(range(len(sections))):
            if j < len(sections[i]) and sections[i][j]:
                put(p, 40 + i * (width + gap), y + j * step,
                    sections[i][j], size, width)


def grid(p, y, rows):
    xs = [40, 195, 380, 560]
    ys = [y + 24 * i for i in range(3 + len(rows))]
    p.draw_rect((xs[0], y, xs[-1], ys[2]), color=None, fill=(.90, .96, .95))
    for j, h in enumerate(ys):
        p.draw_line((xs[1] if j == 1 else xs[0], h), (xs[-1], h), color=SEA, width=.6)
    for i, x in enumerate(xs):
        p.draw_line((x, ys[1] if i == 2 else y), (x, ys[-1]), color=SEA, width=.6)
    put(p, 52, y+29, "Station", 11)
    put(p, 372, y+16, "Depth (cm)", 11, center=True)
    for i, name in enumerate(["Dawn", "Noon"]):
        put(p, xs[i+1]+12, y+40, name)
    for j, row in enumerate(rows):
        for i, value in enumerate(row):
            put(p, xs[i]+12, y+64+j*24, value)


def paper():
    doc = pdf.open()
    p = canvas(doc)
    folio(p, 41)
    put(p, 300, 79, "Sampling a tidal pool", 23, center=True)
    put(p, 300, 105, "An Li and Mira Yu", 12, center=True)
    put(p, 300, 123, "Estuary Methods Laboratory, North Inlet", 10, center=True)
    put(p, 40, 159, "Abstract", 15, color=SEA)
    put(p, 40, 179, "We compare depth readings at four sites and keep both the morning and midday observations.")
    put(p, 40, 197, "A second visit tests whether sediment can cover a marked reference line during a rising tide.")
    put(p, 40, 232, "1 Sampling design", 15, color=SEA)
    columns(p, 257, [
        ["Lime markers outline the upstream pool.", "Amber pins mark a quiet corner by the bank.",
         "Quartz grains remain visible on the bed.", "Two teams repeat this walk at noon."],
        ["Reeds shelter the downstream station.", "Wind moves the floating marker east.",
         "Cedar stakes remain on the original line.", "All readings use the same scale."]], 11, 17)
    put(p, 40, 354, "Table 1. Paired depth observations", 12, color=SEA)
    grid(p, 367, [("Inlet", "12.5", "14.0"), ("Bench", "7.0", "9.5")])
    put(p, 40, 501, "1.1 Local correction", 14, color=SEA)
    columns(p, 528, [
        ["Slate marks a stable reference height.", "Blue strokes define a second water line.",
         "Silver ticks subdivide the vertical scale.", "Values are retained before rounding."],
        ["Dune sand can obscure the lowest tick.", "Coral chips interfere with the pointer.",
         "Green tape shows the last visible tick.", "The correction is recorded below."]], 11, 17)
    put(p, 237, 630, "β = x", 16)
    end = 237 + FONT.text_length("β = x", fontsize=16)
    put(p, end, 635, "1", 10)
    put(p, end+7, 623, "2", 10)
    put(p, end+16, 630, " + α", 16)
    put(p, 534, 630, "(7)", 12)
    put(p, 40, 681, "The team notes a second uncertainty when the downstream marker becomes", 11)
    put(p, 40, 743, "* Scale divisions are centimetres. All observations here are synthetic.", 8)
    p = canvas(doc)
    folio(p, 42)
    put(p, 40, 66, "submerged. The record below continues the paired readings from the previous page.")
    put(p, 40, 103, "Table 1 (continued). Paired depth observations", 12, color=SEA)
    grid(p, 116, [("Creek", "9.0", "11.0"), ("Bar", "6.5", "8.0")])
    put(p, 40, 251, "2 Observations", 15, color=SEA)
    columns(p, 277, [
        ["Birch floats turn.", "Foam drifts west.", "Ripples begin to spread.", "The inlet stays calm."],
        ["Pine cones gather.", "Gravel remains dry.", "Pebbles mark the bank.", "The creek fills."],
        ["Kelp strands bend.", "Shells scatter.", "Sand covers the rod.", "The bar disappears."]], 11, 17)
    p.draw_rect((85, 366, 515, 473), color=SEA, width=.8)
    pts = [(92,462),(156,404),(220,417),(286,378),(365,441),(440,419),(507,432)]
    p.draw_polyline(pts, color=SEA, width=2)
    for x,y in pts:
        p.draw_circle((x,y), 3, color=SEA, fill=SEA)
    put(p, 300, 495, "Figure 2. Field sketch of the water line.", 11, center=True)
    put(p, 40, 544, "3 观测记录", 16, color=SEA)
    put(p, 40, 570, "潮水漫过标记，午间再次读取水深。图中的折线仅为示意，未提供风速。", 12)
    put(p, 40, 617, "References", 15, color=SEA)
    put(p, 40, 645, "[1] Yu M. Notes on field methods. Synthetic teaching example, vol. 1.", 10)
    put(p, 40, 666, "[2] Li A. Coastal surveys. Synthetic teaching example, vol. 2.", 10)
    return doc


def narrow(dest):
    """A borderless table in just one column, concurrent with a second field log."""
    with pdf.open() as doc:
        for n in (1,2):
            p=canvas(doc)
            folio(p, 50+n)
            near,far=(40,318) if n==1 else (318,40)
            put(p, 300, 81, "Two simultaneous field logs", 19, center=True)
            put(p, 40, 138, "Abstract: Two crews record tidal conditions from independent sites.")
            put(p, 40, 159, "Keywords: sediment, tide, pool", 10)
            put(p, 40, 211, str(n)+" Shore and channel", 14, color=SEA)
            for i in range(16):
                put(p, far, 261+i*18, f"Channel {i+1:02d}    Probe depth {24+i} cm.", 10, 235)
            for i in range(3):
                put(p, near, 261+i*18, f"Shore {i+1:02d}    Low tide at 08:{12+i:02d}.", 10, 235)
            put(p, near, 333, f"Table {n+1}. Temperatures by station", 11, color=SEA)
            for i,row in enumerate([("Site","AM","PM"),("Bay","11.5","13.0"),("Rock","12.5","14.0")]):
                for offset,t in zip([5,95,180],row):
                    put(p, near+offset, 351+i*18, t, 10)
            for i in range(6):
                put(p, near, 423+i*18, f"Shore {i+4:02d}    High tide at 14:{20+i:02d}.", 10, 235)
            put(p, 40, 625, "The table should remain in the shore log, separate from the channel readings.", 11)
            put(p, 40, 741, "† Times are local.", 8)
            put(p, 318, 741, "‡ Temperature unit is not specified.", 8)
        doc.save(dest / "narrow.pdf", deflate=True)


def build(dest, extra=False):
    dest.mkdir(parents=True, exist_ok=True)
    doc = paper()
    doc.save(dest / "paper.pdf", deflate=True)
    case = {"case_id":"estuary-demo", "material":"paper.pdf",
            "output_contract":{"required_fields":["title","sections","tables","equations",
                                                  "figures","references","reading_order"]}}
    (dest / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
    (dest / "task.md").write_text("Parse the original PDF in physical page order. Preserve evidence.",encoding="utf-8")
    if extra:
        narrow(dest)
        with pdf.open() as sheet, pdf.open() as scan:
            page = canvas(sheet)
            put(page, 45, 105, "Field log: sediment at noon", 24)
            put(page, 45, 157, "Water reached the marked line.", 17)
            pix = page.get_pixmap(matrix=pdf.Matrix(2,2), colorspace=pdf.csGRAY)
            sp = scan.new_page(width=600, height=800)
            sp.insert_image(sp.rect, stream=pix.tobytes("png"))
            scan.save(dest / "scan.pdf", deflate=True)
            doc.insert_pdf(scan)
            doc.save(dest / "mixed.pdf", deflate=True)
        (dest / "broken.pdf").write_bytes(b"%PDF-1.4\n[truncated]")
    doc.close()
    print(dest / "paper.pdf")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("directory", type=Path)
    ap.add_argument("--extra", action="store_true", help="add a column stress test, image-only, mixed and invalid files")
    args = ap.parse_args()
    build(args.directory, args.extra)
