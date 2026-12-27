"""Synthetic regression checks. No external method is started and no files are written."""
import json
import sys
import unittest
from decimal import Decimal as D
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import compare, dump, load, pointer, resolve
from residuals import calculate, number, valid_unit


def measure(x, **changes):
    m = {"ref": "10", "read": {"a": "/v"}, "rel": "0.095",
         "match": {"a": {"/unit": {"text": "ms"}}}, "control": []}
    return compare({"unit": "ms", "v": x}, {**m, **changes}, "a")


class Checks(unittest.TestCase):
    def test_denominator(self):
        # One extra millisecond. Dividing by the observation would reverse this decision.
        self.assertLess(Fraction(1, 11), Fraction(95, 1000))
        self.assertEqual(measure(11)["decision"], "outside")
        self.assertEqual(measure(-11, ref="-10")["relative_error"], "0.1")

    def test_closed_boundary(self):
        self.assertTrue(measure(D("10.95"))["within"])
        self.assertFalse(measure(D("10.950000000000000001"))["within"])
        self.assertTrue(measure(11, abs="1")["within"])

    def test_zero_target(self):
        self.assertEqual(measure(0, ref="0")["decision"], "unresolved")
        self.assertTrue(measure(0, ref="0", abs="0")["within"])

    def test_no_coercion(self):
        for x in (True, None, "10", D("NaN"), D("Infinity")):
            with self.assertRaises(ValueError):
                measure(x)
        for x in ("", "3,4", "1_0", "5%", "1e999"):
            with self.assertRaises(ValueError):
                number(x)

    def test_unit_evidence(self):
        for unit in ("unknown", "?", "", "未提供", "mV ", "NA", None):
            self.assertFalse(valid_unit(unit))
        self.assertTrue(valid_unit("1"))
        self.assertTrue(valid_unit("nA"))
        with self.assertRaises(ValueError):
            calculate(HERE / "example/readings.csv", "reported_mV", "reference_mV", "device", "unknown")

    def test_pointer(self):
        self.assertEqual(pointer({"a/b": [{"~": 7}]}, "/a~1b/0/~0"), 7)
        with self.assertRaises(ValueError):
            pointer([0], "/-1")

    def test_same_rows_different_weights(self):
        root = HERE / "example"
        table = calculate(root / "readings.csv", "reported_mV", "reference_mV", "device", "mV", count=4)
        self.assertEqual(sum(D(row["contribution"]) for row in table["details"].values()),
                         D(table["group_minus_row"]))
        plan = load(HERE / "plan.json")
        checks = resolve(root, plan, set())
        metric = next(iter(checks.values()))
        common = {"unit": table["unit"], "devices": table["groups"], "metric": "MAE"}
        a = {**common, "n": table["rows"], "mae": D(table["group_mae"])}
        b = {**common, "observations": table["rows"], "summary": {"loss": D(table["row_mae"])}}
        self.assertTrue(compare(a, metric, "A")["within"])
        result = compare(b, metric, "B")
        self.assertFalse(result["within"])
        self.assertEqual(result["decision"], "control_only")
        b["summary"]["loss"] = a["mae"]
        self.assertEqual(compare(b, metric, "B")["decision"], "control_only")
        for change in ({"unit": "V"}, {"n": 3}, {"devices": 1}, {"unit": None}):
            with self.assertRaises(ValueError):
                compare({**a, **change}, metric, "A")

    def test_same_number_wrong_statistic(self):
        root = HERE / "example"
        m = next(iter(resolve(root, load(HERE / "plan.json"), set()).values()))
        values = calculate(root / "readings.csv", "reported_mV", "reference_mV", "device", "mV", metric="rmse")
        self.assertTrue(all("contribution" not in t for t in values["details"].values()))
        self.assertEqual(D(values["row_rmse"]), D(m["ref"]))
        wrong = {"n": 4, "devices": 2, "metric": "RMSE", "unit": "mV", "mae": D(values["row_rmse"])}
        with self.assertRaisesRegex(ValueError, "/metric"):
            compare(wrong, m, "A")

    def test_global_and_local_evidence(self):
        plan = load(HERE / "plan.json")
        next(iter(plan["metrics"].values()))["match"] = {"/step": 1}
        m = next(iter(resolve(HERE / "example", plan, set()).values()))
        obs = {"n": 3, "devices": 2, "step": 1, "unit": "mV", "metric": "MAE", "mae": D("4.5")}
        with self.assertRaisesRegex(ValueError, "/n"):
            compare(obs, m, "A")

    def test_new_fields_and_decimal_context(self):
        plan = {"basis": "synthetic counterexample", "runs": {"M": "method.py"},
                "metrics": {"latency": {"ref": "10", "unit": "ms", "abs": 1,
                                        "read": "/stats/0/p50", "unit_read": "/stats/0/u",
                                        "match": {"/step": D("0.1")}}}}
        m = json.loads(dump(resolve(HERE / "example", plan, set())))["latency"]
        obs = {"stats": [{"p50": 9, "u": "ms"}], "step": D("0.1")}
        self.assertTrue(compare(obs, m, "M")["within"])
        with self.assertRaises(ValueError):
            compare({**obs, "step": "0.1"}, m, "M")
        with self.assertRaises(ValueError):
            compare({"stats": [{"p50": 9}], "step": D("0.1")}, m, "M")

    def test_separate_claims(self):
        plan = load(HERE / "plan.json")
        a = next(iter(plan["metrics"].values()))
        a.update(only=["A"], control=[])
        spec = next(iter(resolve(HERE / "example", plan, set()).values()))
        self.assertEqual(list(spec["read"]), ["A"])
        a["only"] = ["missing"]
        with self.assertRaises(ValueError):
            resolve(HERE / "example", plan, set())

    def test_no_invented_tolerance(self):
        plan = load(HERE / "plan.json")
        m = next(iter(plan["metrics"].values()))
        del m["abs"]
        with self.assertRaises(ValueError):
            resolve(HERE / "example", plan, set())
        m["rel"] = -1
        with self.assertRaises(ValueError):
            resolve(HERE / "example", plan, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
