"""Local counterexamples. No input from the user's library."""
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contract import check, load
from library import build, digest, match
from notes import citation, execute, gather, recovery, source_file
from readers import read

if len(sys.argv) != 2 or not __debug__:
    raise SystemExit("python -B -X utf8 examples/checks.py NEW_DIR (run without -O)")
BASE = Path(sys.argv[1])
BASE.mkdir(parents=True, exist_ok=False)


def put(rel, data):
    path = BASE / rel
    path.parent.mkdir(exist_ok=True, parents=True)
    if not isinstance(data, str):
        data = json.dumps(data, ensure_ascii=False)
    path.write_text(data, encoding="utf8", newline="")
    return path


def rejects(error, function, *args):
    try:
        function(*args)
    except error:
        return
    raise AssertionError(f"expected {error.__name__}")


def positions():
    data = read(put("pages/a.txt", "one one\nflow 4\nmL\fsecond\nflow 4\nmL"))
    assert match(data.units, "one")["in_scope"] == 2
    assert match(data.units, "flow 4\nmL", {"page": 2})["hits"][0]["end_line"] == 3
    assert match(data.units, "mL\nsecond")["state"] == "not_found"
    assert match(data.units, "mL", {"page": 3})["state"] == "location_conflict"
    assert match(data.units, "ML")["state"] == "not_found"


def versions():
    quote = "The change is significant."
    put("versions/a.txt", quote)
    put("versions/mirror.txt", quote)
    put("versions/b.txt", "Withdrawn statement: "+quote)
    put("versions/c.txt", "The change is not significant.")
    put("versions/notes.json", [
        {"id": 1, "source": "mirror.txt", "quote": quote},
        {"id": 1, "source": "A", "quote": quote, "confidence": "0.4"},
        {"source": "X", "quote": quote}, {"source": "A", "quote": quote, "page": "iv"},
        {"source": "A", "comment": quote}, {"source": "missing", "quote": quote}])
    rules = {"aliases": {"A": "a.txt", "X": ["b.txt", "c.txt"]},
             "versions": [["A", "b.txt", "internal branch 1"], ["A", "c.txt", "internal branch 2"]]}
    result = build(BASE/"versions", rules)
    assert len(result["duplicates"]) == 1
    notes = result["notes"]
    comparisons = notes[0]["comparisons"]
    assert [c["state"] for c in comparisons] == ["candidate", "not_found"]
    assert "Withdrawn" in comparisons[0]["hits"][0]["context"]
    assert comparisons[0]["via_identical_copy"] == "a.txt"
    assert " not " in comparisons[1]["candidate_diff"]["text"]
    assert [n["anchor"]["state"] for n in notes[1:]] == [
        "review", "ambiguous_source", "location_unavailable", "no_quote", "missing_source"]
    assert any(i["reason"] == "repeated local id" for i in result["issues"])
    original = citation(result, notes[0]["key"])
    assert original["original"]["quote"] == quote and len(original["compare_before_reuse"]) == 2
    for n in notes[1:]:
        card = citation(result, n["key"])
        assert "withheld" in card and "original" not in card
    rules["versions"].append(["b.txt", "mirror.txt", "contradictory memo"])
    edges = build(BASE/"versions", rules)["versions"]
    assert [e["state"] for e in edges] == ["cycle", "declared", "cycle"]


def formats():
    put("formats/case.json", {"workorder": {"case_id": "nested"}, "entries": [
        {"sku": "M", "from": "源.md", "payload": {"selection": "AB", "thought": "check"}}]})
    put("formats/源.md", "AB\n")
    put("formats/amb.csv", 'source,quote,excerpt,comment\n源.md,AB,AC,"first\nsecond"\n')
    put("formats/clip.html", '<script>ignore</script><p><mark id="m">t<b>ag</b></mark></p>')
    put("formats/x.jsonl", '{"source":"源.md","type":"ink","text":"AB"}\n{\n')
    put("formats/skip.txt", '==outside==')
    rules = {"skip": {"skip.txt": "out of scope"}, "fields": {"case.json": {
        "id": "sku", "quote": "payload/selection", "comment": "payload/thought", "source": "from"}}}
    r = gather(BASE/"formats", rules)
    assert r["case_id"] == "nested" and len(r["notes"]) == 4
    assert [n["anchor"]["state"] for n in r["notes"]] == ["no_quote", "unique", "embedded", "no_quote"]
    assert r["notes"][0]["mark"]["at"]["end_line"] == 3
    assert r["notes"][1]["mark"]["at"]["pointer"] == "/entries/0"
    assert r["notes"][2]["mark"]["quote"] == "tag"
    assert all("sha256" not in f for f in r["files"] if f["state"] == "skipped")
    assert {"text role unknown", "invalid JSON line", "multiple columns for quote"} <= {
        x["reason"] for x in r["issues"]}


def documents():
    path = BASE/"lab.docx"
    # A small WordprocessingML fixture for range boundaries, no external assets.
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(path, "x") as z:
        z.writestr("word/document.xml", f"""<w:document xmlns:w="{ns}"><w:body><w:p>
        <w:r><w:t>ignore </w:t></w:r><w:commentRangeStart w:id="4"/>
        <w:r><w:rPr><w:highlight w:val="cyan"/></w:rPr><w:t>part 1</w:t></w:r></w:p>
        <w:p><w:r><w:t>part 2</w:t></w:r><w:commentRangeEnd w:id="4"/>
        <w:r><w:t> outside</w:t></w:r></w:p></w:body></w:document>""")
        z.writestr("word/comments.xml", f"""<w:comments xmlns:w="{ns}">
        <w:comment w:id="4"><w:p><w:r><w:t>question</w:t></w:r></w:p></w:comment></w:comments>""")
    data = read(path)
    assert data.marks[0]["color"] == "cyan"
    assert data.marks[1]["quote"] == "part 1\npart 2"
    assert data.marks[1]["at"]["end_paragraph"] == 2 and data.marks[1]["comment"] == "question"
    assert read(put("bad.docx", "broken")).gaps
    assert read(put("bad.json", "{")).gaps
    assert read(put("duplicate.json", '{"quote":"A","quote":"B"}')).gaps
    assert not read(put("paper.json", {"type": "paper", "text": "full body"})).marks
    assert match(data.units, "part 1", {"page": 1})["state"] == "location_unavailable"


def recovery_checks():
    source = put("pack/a.txt", "==recover==\n")
    src = BASE/"pack"
    saved = build(src, {})
    index = put("old-index.json", saved)
    cite = ["cite", str(src), str(index), "a.txt::1"]
    assert execute(cite)["original"]["quote"] == "recover"
    dest = BASE/"out/a.txt"
    args = SimpleNamespace(root=src, destination=dest, source="a.txt")
    assert recovery(args, saved)["verified"]
    rejects(FileExistsError, recovery, args, saved)
    assert digest(dest) == digest(source)
    args.destination = src/"b.txt"
    rejects(ValueError, recovery, args, saved)
    put("pack/a.txt", "changed\n")
    rejects(ValueError, source_file, src, saved, "a.txt")
    assert digest(dest) != digest(source)
    assert "withheld" in execute(cite) and "original" not in execute(cite)


def contracts():
    order = {"case_id": "k", "output_contract": {"required": ["a.b", "xs"],
             "properties": {"xs": {"type": "array", "minItems": 1, "items": {
                 "properties": {"q": {"type": "integer"}}, "required": ["q"]}}}}}
    good = {"case_id": "k", "a": {"b": 2}, "xs": [{"q": 2}]}
    assert not check(order, good)["errors"]
    bad = {"case_id": "other", "xs": [{"q": True}, {}]}
    assert len(check(order, bad)["errors"]) == 4
    assert check({"case_id": "k", "output_contract": ["a", "other"]}, good)["errors"]
    rejects(ValueError, load, put("dup.json", '{"k": 1, "k": 2}'))
    rejects(ValueError, load, put("number.json", '{"k": 1e500}'))


def pdf_quads():
    try:
        import fitz
    except ImportError:
        print("SKIP PDF | PyMuPDF unavailable")
        return False
    path = BASE/"two.pdf"
    with fitz.open() as pdf:
        p = pdf.new_page(width=450, height=200)
        for y, left, right in [(50, "F7 filtered water", "adjacent false claim"),
                               (78, "wrong line", "recheck 4 C")]:
            for x, s in [(35, left), (235, right)]:
                p.insert_text((x, y), s)
        m = p.add_highlight_annot(p.search_for("F7 filtered water", quads=True) +
                                  p.search_for("recheck 4 C", quads=True))
        m.set_info(content="verify two spans")
        m.update()
        p.set_rotation(90)
        p.add_ink_annot([[(20, 90), (30, 95), (35, 87)]])
        pdf.new_page(width=100, height=100)
        pdf.save(path)
    with fitz.open(path) as pdf:
        page = pdf[0]
        baseline = page.get_text("text", clip=next(page.annots()).rect)
    r = read(path)
    result = r.marks[0]
    print("rectangle", baseline.splitlines(), "| quads", result["quote"].splitlines())
    assert "wrong line" in baseline and "adjacent" in baseline
    assert result["quote"] == "F7 filtered water\nrecheck 4 C"
    assert result["at"]["rotation"] == 90 and len(result["at"]["quads"]) == 2
    assert result["comment"] == "verify two spans" and not r.marks[1].get("quote")
    assert {g["reason"] for g in r.gaps} >= {"ink not transcribed", "no selectable text"}
    return True


for test in (positions, versions, formats, documents, recovery_checks, contracts, pdf_quads):
    if test() is not False:
        print("OK", test.__name__)
