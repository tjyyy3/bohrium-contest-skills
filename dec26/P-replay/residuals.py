"""Independent audit of an explicitly selected CSV table of aligned pairs."""
import argparse
import csv
import json
import re
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from pathlib import Path


def valid_unit(unit):
    missing = {"", "-", "?", "unknown", "n/a", "none", "null", "unspecified",
               "未报告", "未知", "未提供", "不明"}
    return isinstance(unit, str) and unit == unit.strip() and unit != "NA" and unit.casefold() not in missing


def number(x):
    if isinstance(x, (int, float, Decimal, str)) and not isinstance(x, bool):
        if isinstance(x, str) and not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", x):
            raise ValueError("not a plain decimal number")
        try:
            value = Decimal(str(x))
        except InvalidOperation:
            raise ValueError("invalid number") from None
        if value.is_finite() and len(value.as_tuple().digits) <= 100 and abs(value.as_tuple().exponent) <= 500:
            return Fraction(value)
    raise ValueError("missing, non-finite or out-of-range number")


def show(q):
    with localcontext() as ctx:
        ctx.prec = 34
        return str(Decimal(q.numerator) / Decimal(q.denominator))


def calculate(path, measured, reference, group, unit, *, unit_column=None, key=None, count=None,
              metric="mae"):
    if metric not in ("mae", "bias", "mse", "rmse"):
        raise ValueError("unknown metric")
    fields = [x for x in [measured, reference, group, unit_column] if x is not None]
    if not valid_unit(unit) or any(not f.strip() for f in fields) or len(set(fields)) != len(fields):
        raise ValueError("need unit and distinct named columns")
    cells, seen = {}, set()
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream, strict=True)
        names = rows.fieldnames or []
        need = fields + ([key] if key else [])
        if len(names) != len(set(names)) or not set(need) <= set(names):
            raise ValueError("missing or duplicate header")
        for row in rows:
            if None in row or None in row.values() or any(not row[k].strip() for k in need):
                raise ValueError(f"bad record ending at line {rows.line_num}")
            if key:
                if row[key] != row[key].strip():
                    raise ValueError(f"ambiguous key at line {rows.line_num}")
                if row[key] in seen:
                    raise ValueError(f"duplicate observation at line {rows.line_num}")
                seen.add(row[key])
            if unit_column and row[unit_column] != unit:
                raise ValueError(f"unit mismatch at line {rows.line_num}")
            delta = number(row[measured]) - number(row[reference])
            name = row[group]
            if name != name.strip():
                raise ValueError(f"ambiguous group at line {rows.line_num}")
            n, total, signed, squares = cells.get(name, (0, 0, 0, 0))
            cells[name] = (n + 1, total + abs(delta), signed + delta, squares + delta * delta)
    n = sum(t[0] for t in cells.values())
    if n == 0 or count is not None and n != count:
        raise ValueError(f"unexpected observation count {n}")
    column = {"mae": 1, "bias": 2, "mse": 3, "rmse": 3}[metric]
    pooled = sum(t[column] for t in cells.values()) / n
    means = [t[column] / t[0] for t in cells.values()]
    equal_groups = sum(means) / len(cells)
    result = {"rows": n, "groups": len(cells), "metric": metric,
              "unit": f"({unit})^2" if metric == "mse" else unit}
    if metric == "rmse":
        with localcontext() as ctx:
            ctx.prec = 48

            def root(x):
                return (Decimal(x.numerator) / Decimal(x.denominator)).sqrt()

            pooled = root(pooled)
            result["root_of_mean_group_mse"] = str(root(equal_groups))
            equal_groups = sum(map(root, means)) / len(means)
            result["group_minus_row"] = str(equal_groups - pooled)
            result["row_rmse"], result["group_rmse"] = str(pooled), str(equal_groups)
    else:
        result.update({f"row_{metric}": show(pooled), f"group_{metric}": show(equal_groups),
                       "group_minus_row": show(equal_groups - pooled)})
    details = {}
    for name, (size, total, signed, squares) in cells.items():
        record = {"n": size, "sum_abs": show(total), "sum_signed": show(signed), "sum_sq": show(squares)}
        if metric != "rmse":
            weight_delta = Fraction(1, len(cells)) - Fraction(size, n)
            mean = cells[name][column] / size
            record["contribution"] = show(weight_delta * mean)
        details[name] = record
    result["details"] = details
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for field in ("path", "measured", "reference", "group", "unit"):
        cli.add_argument(field)
    cli.add_argument("--metric", choices=("mae", "bias", "mse", "rmse"), default="mae")
    cli.add_argument("--unit-column")
    cli.add_argument("--key", help="unique observation ID")
    cli.add_argument("--count", type=int)
    try:
        print(json.dumps(calculate(**vars(cli.parse_args())), ensure_ascii=False, indent=2))
    except (OSError, csv.Error, ValueError) as error:
        cli.exit(2, f"no comparison: {error}\n")
