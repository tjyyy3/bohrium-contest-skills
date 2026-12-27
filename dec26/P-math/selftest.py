"""Offline synthetic examples. No hidden cases, network, model or output files."""
import copy
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from delivery import Builder, check, replay
from quantities import run
from reader import Index, concordance, read_json, xml_root
from structure import describe, fingerprint, text

ROOT = Path(__file__).resolve().parent / "examples"


def expect(ok, what):
    if not ok:
        raise AssertionError(what)


def pairs():
    a, b, c, d = ["<mi>" + x + "</mi>" for x in "abcd"]
    plus = "<mo>+</mo>"
    one = "<mn>1</mn>"
    def node(t, *args):
        return "<" + t + ">" + "".join(args) + "</" + t + ">"
    r = node("mrow", b, plus, c)
    t = node("mrow", b, plus, one)
    cells = [node("mtd", item) for item in (a, b, c, d)]
    return [
        (node("mfrac", a, r), node("mfrac", a, b) + plus + c, r"\frac{a}{b + c}", r"\frac{a}{b} + c"),
        (node("msub", a, t), node("msub", a, b) + plus + one, "a_{b + 1}", "a_{b} + 1"),
        (node("msqrt", t), node("msqrt", b) + plus + one, r"\sqrt{b + 1}", r"\sqrt{b} + 1"),
        (node("msup", a, t), node("msup", a, b) + plus + one, "a^{b + 1}", "a^{b} + 1"),
        (node("msubsup", a, b, c), node("msub", a, node("msup", b, c)), "a_{b}^{c}", "a_{b^{c}}"),
        (node("mroot", a, b), node("msub", a, b), r"\sqrt[b]{a}", "a_{b}"),
        (node("mtable", node("mtr", *cells[:2]), node("mtr", *cells[2:])), node("mtable", node("mtr", *cells)),
         r"\begin{matrix} a & b \\ c & d \end{matrix}", r"\begin{matrix} a & b & c & d \end{matrix}"),
        ('<mfenced open="[" close="]">' + a + b + "</mfenced>", node("mfenced", a, b), "[ a, b ]", "( a, b )")
    ]


def contrast():
    flat = struct = matched = 0
    fixtures = pairs()
    for raw1, raw2, tex1, tex2 in fixtures:
        n1, n2 = [xml_root(("<math>" + s + "</math>").encode()) for s in (raw1, raw2)]
        flat += text(n1) != text(n2)
        struct += fingerprint(n1) != fingerprint(n2)
        for n, t in ((n1, tex1), (n2, tex2)):
            x = describe(n)
            expect(not x["flags"] and x["latex"] == t, (x["latex"], t))
            matched += 1
    print(f"Constructed collisions: distinct by joined leaf text {flat}/{len(fixtures)}, by tree {struct}/{len(fixtures)}. TeX references {matched}/{len(fixtures) * 2}.")
    expect(flat == 0 and struct == len(fixtures), "collision test")


def example(name):
    folder = ROOT / name
    case = read_json(folder / "case.json")
    index = Index().scan(folder)
    index.update(case_id=case["case_id"], output_contract=case["output_contract"])
    result = Builder(index).build(read_json(ROOT / (name + "-plan.json")))
    errors, _ = check(case, result)
    expect(not errors, errors)
    print(name, result["status"], "replayed", replay(index, result))
    return index, result


def checks(index, result):
    eq = index["formulas"]["E1"]
    expect(len(index["formulas"]) == 1 and eq["copies"][0]["match"] == "id+tree", "join")
    expect(eq["xref_from"] and eq["source"]["ids"] == ["vel"], "xref")
    expect(eq["latex"] == r"v_{i} = \frac{x_{i} - x_{i - 1}}{\tau_{i}}", "subscripts")
    print("Formula:", eq["latex"], "at", eq["source"]["file"], eq["source"]["at"])
    print("Input aliases:", eq["model"]["aliases"])
    _, links = concordance(index, "E1")
    expect(any(("S2", "base only") in r["passages"] for r in links), "base is only a lead")
    expected = result["checks"][0]
    expect(expected["outcome"] == "exact_match" and expected["in_target_unit"] == ["-2", "m/s"], "example value")
    job = expected["request"]
    def changed(alias, val):
        other = copy.deepcopy(job)
        other["values"][alias] = val
        return other
    tasks = [
        ("wrong sign", dict(job, target=[2, "m/s"]), "mismatch"),
        ("ms read as s", changed("q3", [15, "s"]), "mismatch"),
        ("reversed", dict(job, expr="(q2-q1)/q3"), "different_tree"),
        ("index alias", dict(job, symbols={**eq["model"]["aliases"], "q1": "x_{i+1}"}), "symbol_mismatch"),
        ("length as time", changed("q3", [15, "mm"]), "dimension_mismatch"),
        ("unit absent", changed("q3", [15, ""]), "unknown_unit"),
        ("zero time", changed("q3", [0, "ms"]), "out_of_domain"),
        ("before first", changed("i", [0, "1"]), "out_of_domain"),
        ("after last", changed("i", [5, "1"]), "out_of_domain"),
        ("not integer", changed("i", ["1.5", "1"]), "out_of_domain"),
        ("unknown operand", {"expr": "a/b", "values": {"a": [3, "m"]}}, "missing_input"),
        ("non-arithmetic call", {"expr": "f(1)"}, "invalid"),
    ]
    for label, request, outcome in tasks:
        r = run(request, index["formulas"])
        expect(r["outcome"] == outcome, (label, r))
        if label == "wrong sign":
            expect(r["opposite_sign"], "sign")
        if label == "ms read as s":
            expect(r["power_of_ten_ratio"] == -3, "scale")
            print("15 s instead of 15 ms:", r["outcome"], "ratio to record", r["computed_over_target"])
    print("Exact steps in SI:", expected["steps_SI"])
    print("Recorded value", *expected["in_target_unit"], "| injected changes and invalid requests detected", str(len(tasks)) + "/" + str(len(tasks)))
    for t in ("-1", "0", "1", "2"):
        r = run({"expr": "(t**2-1)/(t-1)", "values": {"t": [t, "1"]}, "target": [int(t) + 1, "1"]}, {})
        expect(r["outcome"] == ("out_of_domain" if t == "1" else "exact_match"), t)
    print("Cancellation: samples agree at -1, 0, 2. At 1 the original denominator is zero.")
    tamper = []
    for item in ("text", "locator", "formula", "calculation"):
        r = copy.deepcopy(result)
        if item == "text":
            r["variables"][0]["evidence"][0]["normalized_excerpt"] = "invented"
        if item == "locator":
            r["sources"][1]["at"] = "L1"
        if item == "formula":
            r["formulas"][0]["structure"] = []
        if item == "calculation":
            r["checks"][0]["computed_SI"] = "2 m s^-1"
        try:
            replay(index, r)
        except ValueError:
            tamper.append(item)
    expect(len(tamper) == 4, "replay")
    print("Replay rejected changes to", ", ".join(tamper))


def conflict():
    x = Index()
    for name, op in (("publisher-source.xml", "−"), ("source-formulas.xml", "+")):
        x.xml(name, xml_root(('<formula id="same"><math><mi>x</mi><mo>' + op + '</mo><mi>y</mi></math></formula>').encode()))
    expect(len(x.formulas) == 2 and all(v["flags"] for v in x.formulas.values()), "same ID different tree")
    expect(describe(xml_root(b"<math><mfrac><mi>x</mi></mfrac></math>"))["flags"], "truncated")
    print("Conflicting trees retained separately. Incomplete fraction flagged.")


def scope_checks():
    inputs = [
        ("<mi>x+y</mi>", "review_required"),
        ('<mi mathvariant="bold">v</mi>', "unsupported"),
        ("<msub><mi>x</mi><mrow><mi>i</mi><mo>−</mo></mrow></msub>", "review_required"),
        ("<mo>(</mo><mi>u</mi>", "review_required"),
        ("<mi>a</mi><mo>−</mo><mrow><mi>b</mi><mo>−</mo><mi>c</mi></mrow>", "unsupported"),
        ("<msubsup><mi>x</mi><mi>i</mi><mn>2</mn></msubsup>", "exact_match"),
    ]
    for rhs, outcome in inputs:
        index = Index()
        index.xml("formula.xml", xml_root(("<math><mi>z</mi><mo>=</mo>" + rhs + "</math>").encode()))
        report = run({"equation": "E1", "values": {"q1": [3, "cm"]}, "target": [9, "cm^2"]}, index.formulas)
        expect(report["outcome"] == outcome, (rhs, report))
    print("Scalar scope: ambiguous inputs left for review, indexed square checked.")


def main():
    contrast()
    scope_checks()
    conflict()
    index, r = example("measurement")
    checks(index, r)
    summary, result = example("summary")
    expect(not summary["formulas"] and result["status"] == "partial" and "checks" not in result, "missing data")
    print("Reported only:", result["observations"][0]["metric"], "|", result["recalculation"])
    print("OK. Synthetic checks only.")

if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
