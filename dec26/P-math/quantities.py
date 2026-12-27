"""A small exact arithmetic checker. Input expressions are never executed."""
import ast
import math
import operator
import re
from dataclasses import dataclass
from fractions import Fraction as F

ZERO = (0, 0, 0, 0, 0, 0, 0)
UNIT = {"1": (1, ZERO), "%": (F(1, 100), ZERO), "ppm": (F(1, 10**6), ZERO)}
for i, b in enumerate(("m", "kg", "s", "A", "K", "mol", "cd")):
    UNIT[b] = (1, tuple(int(i == j) for j in range(7)))
UNIT.update({"Hz": (1, (0, 0, -1, 0, 0, 0, 0)), "N": (1, (1, 1, -2, 0, 0, 0, 0)),
             "Pa": (1, (-1, 1, -2, 0, 0, 0, 0)), "J": (1, (2, 1, -2, 0, 0, 0, 0)),
             "W": (1, (2, 1, -3, 0, 0, 0, 0)), "L": (F(1, 1000), (3, 0, 0, 0, 0, 0, 0)),
             "g": (F(1, 1000), UNIT["kg"][1]), "min": (60, UNIT["s"][1]), "h": (3600, UNIT["s"][1])})
for p, pow10 in {"n": -9, "u": -6, "µ": -6, "μ": -6, "m": -3, "c": -2, "d": -1, "k": 3, "M": 6, "G": 9}.items():
    for base in ("m", "g", "s", "A", "mol", "L", "Hz", "N", "Pa", "J", "W"):
        value, dim = UNIT[base]
        UNIT[p + base] = (value * F(10)**pow10, dim)


class CheckError(ValueError):
    def __init__(self, code, msg):
        self.code = code
        super().__init__(msg)


def need(test, msg, code="invalid"):
    if not test:
        raise CheckError(code, msg)


def number(s):
    need(isinstance(s, (str, int)) and not isinstance(s, bool), "supply decimal numbers as strings or integers")
    s = str(s)
    need(len(s) <= 48 and re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,2})?", s),
         "invalid or out of range decimal: " + s[:48])
    return F(s)


def dims(d):
    return " ".join(k + ("^" + str(i) if i != 1 else "") for k, i in zip(("m", "kg", "s", "A", "K", "mol", "cd"), d) if i) or "1"


def combine(a, b, factor):
    return tuple(i + factor * j for i, j in zip(a, b))


def unit(s):
    need(isinstance(s, str) and s.strip(), "missing unit (1 means dimensionless)", "unknown_unit")
    need(len(s) <= 64, "unit expression too long")
    pieces = re.split(r"([*/])", re.sub(r"\s+", "*", re.sub(r"\s*([*/])\s*", r"\1", s.strip())))
    k, d, sign = F(1), ZERO, 1
    for i, piece in enumerate(pieces):
        if i % 2:
            sign = 1 if piece == "*" else -1
            continue
        m = re.fullmatch(r"([A-Za-zµμ%]+|1)(?:\^(-?[0-9]))?", piece)
        need(m and m[1] in UNIT, "unsupported unit " + repr(piece), "unknown_unit")
        v, base = UNIT[m[1]]
        n = sign * int(m[2] or 1)
        k *= F(v)**n
        d = combine(d, base, n)
    return k, d


@dataclass(frozen=True)
class Quantity:
    value: F | None
    dim: tuple

    def as_text(self):
        return ("?" if self.value is None else str(self.value)) + " " + dims(self.dim)


def quantity(spec):
    if isinstance(spec, str):
        return Quantity(None, unit(spec)[1])
    need(isinstance(spec, list) and len(spec) == 2, "quantity must be [decimal,unit] or a unit string")
    value, u = spec
    k, d = unit(u)
    return Quantity(number(value) * k, d)


def compatible(a, b, context):
    need(a.dim == b.dim, context + ": " + dims(a.dim) + " vs " + dims(b.dim), "dimension_mismatch")


def expression(s):
    need(isinstance(s, str) and 0 < len(s) <= 500 and re.fullmatch(r"[a-zA-Z0-9_+*/().<>=! \-]+", s),
         "use explicit *, / and ** with ASCII aliases")
    try:
        node = ast.parse(s.strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise CheckError("invalid", "invalid arithmetic syntax") from exc
    need(len(list(ast.walk(node))) <= 180, "expression too complex")
    return node

BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
COMPARE = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
         ast.Eq: operator.eq, ast.NotEq: operator.ne}


class Arithmetic:
    def __init__(self, values, steps):
        self.values = values
        self.steps = steps
        self.used = set()

    def evaluate(self, node, s):
        q = self.compute(node, s)
        if q.value is not None:
            need(max(q.value.numerator.bit_length(), q.value.denominator.bit_length()) <= 4096,
                 "rational magnitude limit")
        need(max(map(abs, q.dim)) <= 128, "unit exponent limit")
        if isinstance(node, (ast.BinOp, ast.UnaryOp, ast.Call)):
            self.steps.append([ast.get_source_segment(s, node), q.as_text()])
        return q

    def compute(self, node, s):
        if isinstance(node, ast.Constant):
            return Quantity(number(ast.get_source_segment(s, node)), ZERO)
        if isinstance(node, ast.Name):
            need(node.id in self.values, "no assigned value/unit for " + node.id, "missing_input")
            self.used.add(node.id)
            return self.values[node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            x = self.evaluate(node.operand, s)
            return Quantity(-x.value if x.value is not None and isinstance(node.op, ast.USub) else x.value, x.dim)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("sqrt", "abs"):
            need(len(node.args) == 1 and not node.keywords, "one scalar argument required")
            x = self.evaluate(node.args[0], s)
            v = x.value
            if node.func.id == "abs":
                return Quantity(abs(v) if v is not None else None, x.dim)
            need(all(i % 2 == 0 for i in x.dim), "odd unit exponent under radical, check manually", "unsupported")
            if v is not None:
                need(v >= 0, "negative real radicand", "out_of_domain")
                r = F(math.isqrt(v.numerator), math.isqrt(v.denominator))
                need(r * r == v, "nonrational root: keep symbolic", "unsupported")
                v = r
            return Quantity(v, tuple(i // 2 for i in x.dim))
        need(isinstance(node, ast.BinOp), "unsupported syntax: " + type(node).__name__)
        op = type(node.op)
        a, b = self.evaluate(node.left, s), self.evaluate(node.right, s)
        if op is ast.Pow:
            need(b.dim == ZERO and b.value is not None and b.value.denominator == 1 and abs(b.value) <= 12,
                 "power must be a known integer in [-12,12]", "unsupported")
            n = int(b.value)
            need(not (a.value == 0 and n <= 0), "zero to non-positive power", "out_of_domain")
            return Quantity(a.value**n if a.value is not None else None, tuple(i * n for i in a.dim))
        need(op in BINARY, "unsupported operation")
        if op in (ast.Add, ast.Sub):
            compatible(a, b, "sum/difference")
            d = a.dim
        else:
            need(op is not ast.Div or b.value != 0, "division by zero", "out_of_domain")
            d = combine(a.dim, b.dim, 1 if op is ast.Mult else -1)
        return Quantity(BINARY[op](a.value, b.value) if a.value is not None and b.value is not None else None, d)

    def guard(self, s):
        n = expression(s)
        need(isinstance(n, ast.Compare), "expected a comparison")
        nodes = [n.left] + n.comparators
        vals = [self.evaluate(m, s) for m in nodes]
        for i, (op, a, b) in enumerate(zip(n.ops, vals, vals[1:])):
            need(type(op) in COMPARE, "unsupported comparison")
            literal_zero = any(isinstance(t, ast.Constant) and t.value == 0 for t in nodes[i:i + 2])
            if not literal_zero:
                compatible(a, b, "condition")
            need(a.value is not None and b.value is not None, "cannot test " + s, "missing_input")
            need(COMPARE[type(op)](a.value, b.value), "failed: " + s, "out_of_domain")


def run(job, formulas):
    """Return an auditable local check, never a proof of a general claim."""
    result = {"request": job, "steps_SI": []}
    try:
        calculate(job, formulas, result)
    except CheckError as exc:
        result.update(outcome=exc.code, reason=str(exc))
    return result


def calculate(job, formulas, result):
    need(isinstance(job, dict), "calculation must be an object")
    fields = {"equation", "expr", "symbols", "values", "target", "atol", "where", "integers", "basis", "scope"}
    need(set(job) <= fields, "unknown calculation options: " + str(sorted(set(job) - fields)))
    if "equation" in job:
        key = job["equation"]
        need(isinstance(key, str) and key in formulas, "unknown equation")
        eq = formulas[key]
        need(not eq["flags"], "resolve structural warnings before automatic substitution", "review_required")
        need("model" in eq, eq.get("manual_reason", "review required"), "unsupported")
        mod = eq["model"]
        result.update(model=mod, source=eq["source"])
        s = mod["expr"]
        if "expr" in job:
            need(ast.dump(expression(job["expr"])) == ast.dump(expression(s)),
                 "expression differs from indexed tree (even a valid rearrangement needs justification)", "different_tree")
        if "symbols" in job:
            need(job["symbols"] == mod["aliases"], "alias map differs from indexed symbols", "symbol_mismatch")
    else:
        s = job.get("expr")
        need(isinstance(s, str), "provide equation or expr")
        result["mode"] = "manual expression; source alignment not established"
    spec = job.get("values", {})
    need(isinstance(spec, dict) and len(spec) <= 64, "values must be a short alias map")
    need(all(re.fullmatch(r"[A-Za-z][A-Za-z_0-9]*", k) and k not in ("sqrt", "abs") for k in spec),
         "invalid alias")
    values = {k: quantity(v) for k, v in spec.items()}
    result["values_SI"] = {k: v.as_text() for k, v in values.items()}
    calc = Arithmetic(values, result["steps_SI"])
    guards = job.get("where", [])
    integers = job.get("integers", [])
    need(isinstance(guards, list) and isinstance(integers, list) and len(guards) + len(integers) <= 64, "invalid condition list")
    for k in integers:
        need(isinstance(k, str) and k in values, "unassigned index", "missing_input")
        q = values[k]
        need(q.value is not None, "missing index " + k, "missing_input")
        need(q.dim == ZERO and q.value.denominator == 1, k + " must be a dimensionless integer", "out_of_domain")
        calc.used.add(k)
    for guard in guards:
        calc.guard(guard)
    result["conditions_checked"] = guards
    s = s.strip()
    q = calc.evaluate(expression(s), s)
    result["computed_SI"] = q.as_text()
    if set(values) - calc.used:
        result["unused"] = sorted(set(values) - calc.used)
    need("atol" not in job or "target" in job, "tolerance needs a target")
    if "target" not in job:
        result["outcome"] = "computed" if q.value is not None else "dimensions_only"
        return
    target = job["target"]
    ref = quantity(target)
    compatible(q, ref, "target")
    if q.value is None or ref.value is None:
        need("atol" not in job, "tolerance requires two comparable numbers")
        result["outcome"] = "dimensions_only"
        return
    k, _ = unit(target[1])
    result["in_target_unit"] = [str(q.value / k), target[1]]
    delta = q.value - ref.value
    result["residual_in_target_unit"] = str(delta / k)
    tol = number(job.get("atol", 0)) * k
    need(tol >= 0, "negative tolerance")
    if abs(delta) <= tol:
        result["outcome"] = "exact_match" if delta == 0 else "within_atol"
    else:
        result["outcome"] = "mismatch"
        result["opposite_sign"] = q.value * ref.value < 0
        if ref.value:
            ratio = q.value / ref.value
            result["computed_over_target"] = str(ratio)
            for n in range(-24, 25):
                if n and abs(ratio) == F(10)**n:
                    result["power_of_ten_ratio"] = n
                    break
