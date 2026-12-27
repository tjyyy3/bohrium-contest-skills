"""Pure cell transformations for the transcription audit."""
import re
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction

NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
BOUND = re.compile(r"^([<>≤≥]=?)\s*(.*)$")
STEPS = {"strip": str.strip, "upper": str.upper, "lower": str.lower,
         "casefold": str.casefold, "space": lambda s: " ".join(s.split()),
         "nfkc": lambda s: unicodedata.normalize("NFKC", s),
         "minus": lambda s: s.replace("−", "-")}
SPEC = {"target", "from", "units", "min", "max", "on_range", "missing",
        "decimal", "thousands", "places", "allowed_values", "censored", "invalid", "basis"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fraction(s):
    text = str(s)
    if "/" in text:
        a, b = text.split("/")
        return fraction(a) / fraction(b)
    require(re.fullmatch(NUMBER, text), f"not a decimal: {text[:80]!r}")
    d = Decimal(text)
    require(abs(d.as_tuple().exponent) <= 500 and len(d.as_tuple().digits) <= 500,
            "decimal outside supported precision/exponent")
    return Fraction(d)


def decimal_string(number, places=None):
    """Exact finite decimal, or explicit ties-to-even rounding. Never use floats."""
    if places is None:
        d = number.denominator
        places = 0
        for prime in (2, 5):
            n = 0
            while d % prime == 0:
                n += 1
                d //= prime
            places = max(n, places)
        if d != 1:
            return None
    scaled = round(number * 10**places)
    digits = str(abs(scaled)).zfill(places + 1)
    if places:
        digits = (digits[:-places] + "." + digits[-places:]).rstrip("0").rstrip(".")
    return ("-" if scaled < 0 else "") + digits


def affine(entry):
    a, b = entry if isinstance(entry, list) else (entry, 0)
    a, b = fraction(a), fraction(b)
    require(a != 0, "zero unit multiplier")
    return a, b


def check_spec(spec, name):
    unknown = set(spec) - SPEC
    require(not unknown, f"{name}: unknown measure options {sorted(unknown)}")
    target = spec.get("target", "")
    require(isinstance(target, str), f"{name}: target must be a string")
    for unit, entry in spec.get("units", {}).items():
        require(unit and target, f"{name}: supply units and target")
        pair = affine(entry)
        require(unit != target or pair == (1, 0), f"{name}: target must be identity")
    if spec.get("from"):
        require(spec["from"] == target or spec["from"] in spec.get("units", {}),
                f"{name}: from unit needs a conversion to target")
    for key in ("min", "max"):
        if key in spec:
            fraction(spec[key])
    if "min" in spec and "max" in spec:
        require(fraction(spec["min"]) <= fraction(spec["max"]), f"{name}: min > max")
    require(spec.get("on_range", "flag") in ("blank", "flag", "exclude"), f"{name}: on_range")
    require(spec.get("decimal", ".") in (",", "."), f"{name}: decimal")
    require(spec.get("thousands", "") in ("", ",", ".", " ", "'") and
            spec.get("thousands") != spec.get("decimal", "."), f"{name}: thousands")
    if "places" in spec:
        require(type(spec["places"]) is int and 0 <= spec["places"] <= 200, f"{name}: places")
    for v in spec.get("allowed_values", []):
        fraction(v)
    seen = set()
    for state in ("missing", "censored", "invalid"):
        markers = spec[state]
        require(not seen.intersection(markers), f"{name}: overlapping {state} codes")
        for token, reason in markers.items():
            require((token.strip() or state == "missing") and isinstance(reason, str) and reason.strip(),
                    f"{name}: empty {state} code or reason")
        seen.update(markers)
    require(isinstance(spec.get("basis", ""), str), f"{name}: basis must be a source reference")


def prepare(config, columns):
    valid = {"tables", "case_id", "evidence", "key", "normalize", "maps", "missing",
             "allowed", "dates", "required", "duplicates", "ignore_compare",
             "measures", "near", "bind", "basis"}
    require(not set(config) - valid, f"unknown options: {sorted(set(config)-valid)}")
    keys = config.get("key", [])
    require(isinstance(keys, list) and len(keys) == len(set(keys)), "key must be a list of unique columns")
    policy = config.get("duplicates", "flag")
    require(policy in ("flag", "first_exact", "first_equal", "first") and (keys or policy == "flag"),
            "duplicates requires a key and flag/first_exact/first_equal/first")
    require(type(config.get("near", False)) is bool, "near must be boolean")
    for name in ("required", "ignore_compare", "evidence"):
        require(isinstance(config.get(name, []), list), f"{name} must be a list")
    for section in ("allowed", "maps", "missing", "normalize", "dates", "measures", "bind", "basis"):
        require(isinstance(config.get(section, {}), dict), f"{section} must be an object")
    used = set()
    for name in ("key", "required", "ignore_compare", "normalize", "maps", "missing", "allowed", "dates", "measures"):
        used.update(config.get(name, []))
    for field, reference in config.get("basis", {}).items():
        require(field in columns and isinstance(reference, str), f"basis.{field}: provide column and source")
    for field, steps in config.get("normalize", {}).items():
        require(set(steps.split()) <= set(STEPS), f"{field}: unrecognized normalization")
    measures = config.get("measures", {})
    require(not set(measures) & set(config.get("ignore_compare", [])),
            "cannot ignore a measurement when comparing duplicates")
    for f, values in config.get("allowed", {}).items():
        require(isinstance(values, list) and all(isinstance(v, str) for v in values),
                f"{f}: allowed must list strings")
    for f, instructions in config.get("dates", {}).items():
        fmt = instructions["format"]
        require(not set(instructions) - {"format", "utc", "date_only"} and
                all(type(v) is bool for k, v in instructions.items() if k != "format"),
                f"{f}: invalid date options")
        require("%Y" in fmt and "%m" in fmt and "%d" in fmt, f"{f}: supply full %Y %m %d date")
        require(not instructions.get("utc") or "%z" in fmt, f"{f}: UTC needs %z")
    for f, aliases in config.get("maps", {}).items():
        require(f not in measures, f"{f}: value maps are text only; cannot replace measurements")
        for key, value in aliases.items():
            require(key.strip() and isinstance(value, str) and value.strip() and
                    key not in config.get("missing", {}).get(f, {}),
                    f"{f}: cannot map empty or missing values")
    for f, missing in config.get("missing", {}).items():
        require(all(isinstance(v, str) and v.strip() for v in missing.values()), f"{f}: missing causes")
    units, plans = set(), {}
    for field, block in measures.items():
        steps = config.get("normalize", {}).get(field, "").split()
        require(set(steps) <= {"strip", "space", "nfkc", "minus"}, f"{field}: unsafe numeric normalization")
        base = {k: v for k, v in block.items() if k not in ("by", "rules", "unit_column")}
        by = block.get("by")
        col = block.get("unit_column")
        if col:
            require(col not in units, "each measure needs a distinct unit column")
            units.add(col)
            used.add(col)
        require(bool(by) == ("rules" in block), f"{field}: pair by with rules")
        if by:
            used.add(by)
        plans[field] = {}
        for metric, special in block.get("rules", {"": {}}).items():
            rule = {**base, **special}
            for flags in ("missing", "censored", "invalid"):
                rule[flags] = {**base.get(flags, {}), **special.get(flags, {})}
            check_spec(rule, f"{field}/{metric}")
            plans[field][metric] = rule
        require(plans[field], f"{field}: no rules")
    require(not used - set(columns), f"unrecognized columns: {sorted(used - set(columns))}")
    require(not (set(measures) & (units | set(keys) | {b.get("by") for b in measures.values()})),
            "a measurement cannot also be a unit, key or metric column")
    require(not (units & set(keys)), "use a separate immutable key, not a converted unit")
    context = units | set(keys) | {b.get("by") for b in measures.values()}
    require(not context & set(config.get("ignore_compare", [])), "cannot ignore a key, metric or unit column")
    for section in ("missing", "dates", "allowed"):
        require(not (set(config.get(section, {})) & set(measures)), f"define {section} inside measure or on text only")
    for table in config["tables"]:
        for f, unit in table.get("defaults", {}).items():
            require(f in plans and isinstance(unit, str) and unit.strip(), f"defaults.{f}: expected unit")
            require(any(unit == r.get("target") or unit in r.get("units", {}) for r in plans[f].values()),
                    f"defaults.{f}: unit not covered by any rule")
    return plans


def fail(cell, state, reason, value=""):
    cell.update(state=state, reason=reason, clean=value)


def text_cell(cell, config, numeric):
    field, value = cell["field"], cell["raw"]
    if "\ufffd" in value:
        cell["rule"] = "preserve_encoding_error"
        fail(cell, "invalid", "replacement_character", "" if numeric else value)
        return
    actions = []
    for step in config.get("normalize", {}).get(field, "").split():
        value = STEPS[step](value)
        actions.append(step)
    missing = config.get("missing", {}).get(field, {})
    if not numeric and (not value.strip() or cell["raw"] in missing or value in missing):
        cell["rule"] = " ".join(actions + ["missing"])
        fail(cell, "missing", missing.get(cell["raw"], missing.get(value, "blank")))
        return
    aliases = config.get("maps", {}).get(field, {})
    if value in aliases:
        value = aliases[value]
        require(isinstance(value, str), f"maps.{field}: text replacement required")
        actions.append("map")
    cell.update(clean=value, rule=" ".join(actions) or "identity")
    if numeric:
        return
    if field in config.get("dates", {}):
        instructions = config["dates"][field]
        try:
            dt = datetime.strptime(value, instructions["format"])
        except ValueError:
            fail(cell, "invalid", "date", value)
            return
        if instructions.get("utc"):
            require(dt.tzinfo is not None, f"{field}: UTC requires an offset")
            dt = dt.astimezone(timezone.utc)
        value = dt.date().isoformat() if instructions.get("date_only") else dt.isoformat()
        cell.update(clean=value, rule=cell["rule"] + " date")
    if field in config.get("allowed", {}) and value not in config["allowed"][field]:
        fail(cell, "invalid", "category", value)


def split_number(text, spec):
    point = re.escape(spec.get("decimal", "."))
    group = re.escape(spec.get("thousands", ""))
    whole = r"[0-9]+"
    if group:
        whole = rf"(?:[0-9]{{1,3}}(?:{group}[0-9]{{3}})+|[0-9]+)"
    pattern = rf"([+-]?(?:{whole}(?:{point}[0-9]*)?|{point}[0-9]+)(?:[eE][+-]?[0-9]+)?)\s*(.*)"
    m = re.fullmatch(pattern, text)
    if not m:
        return None, ""
    token, suffix = m.groups()
    if suffix and suffix[0] in "0123456789+-.,":
        return None, ""
    if group:
        token = token.replace(spec["thousands"], "")
    return token.replace(spec.get("decimal", "."), "."), suffix


def measure(cell, unit, metric, spec, default):
    value = cell["clean"].strip()
    prefix = "" if cell["rule"] == "identity" else cell["rule"] + " "
    branch = ".rules." + metric if metric else ""
    cell.update(metric=metric, rule=prefix + "measures." + cell["field"] + branch)
    if spec is None:
        fail(cell, "invalid", "unknown_metric")
        return
    target = spec.get("target", "")
    cell["target"] = target
    cell["basis"] = spec.get("basis", cell["basis"])
    for token in dict.fromkeys((cell["raw"], value)):
        for state in ("missing", "censored", "invalid"):
            if token in spec[state]:
                fail(cell, state, spec[state][token])
                return
    if not value:
        fail(cell, "missing", "blank")
        return
    bound = BOUND.match(value)
    if bound:
        op, limit = bound.groups()
        number, suffix = split_number(limit, spec)
        if limit in ("LOD", "LOQ") or number is not None:
            cell["bound"] = limit
            fail(cell, "censored", op)
        else:
            fail(cell, "invalid", "bad_bound")
        return
    token, suffix = split_number(value, spec)
    if token is None:
        fail(cell, "invalid", "number")
        return
    if unit and unit["state"] == "invalid":
        fail(cell, "invalid", "unit_flagged")
        return
    supplied = unit["clean"].strip() if unit else ""
    source = suffix or supplied or default or spec.get("from", "")
    origin = "inline" if suffix else "column" if supplied else "table" if default else "rule" if source else "unitless"
    cell.update(unit_in=source, unit_source=origin, token=token)
    if suffix and supplied and suffix != supplied:
        declared = {**spec.get("units", {}), target: "1"}
        if not (suffix in declared and supplied in declared and affine(declared[suffix]) == affine(declared[supplied])):
            fail(cell, "invalid", "unit_conflict")
            return
        cell["unit_source"] = "inline+equivalent_column"
    if not source and target:
        fail(cell, "invalid", "unit_missing")
        return
    if source != target and source not in spec.get("units", {}):
        fail(cell, "invalid", "unknown_unit")
        return
    a, b = affine(spec.get("units", {}).get(source, "1"))
    try:
        exact = fraction(token) * a + b
    except (ValueError, ArithmeticError):
        fail(cell, "invalid", "number_precision")
        return
    cell.update(factor=str(a), offset=str(b), exact=str(exact))
    rendered = decimal_string(exact, spec.get("places"))
    if rendered is None:
        fail(cell, "invalid", "rounding_required")
        return
    cell["clean"] = rendered
    if fraction(rendered) != exact:
        cell["rule"] += " round_half_even"
    reason = ""
    if "min" in spec and exact < fraction(spec["min"]):
        reason = "below_min"
    elif "max" in spec and exact > fraction(spec["max"]):
        reason = "above_max"
    elif "allowed_values" in spec and exact not in {fraction(v) for v in spec["allowed_values"]}:
        reason = "not_allowed"
    if reason:
        policy = spec.get("on_range", "flag")
        fail(cell, "outlier", reason, "" if policy == "blank" else rendered)
        cell["rule"] += " " + policy
    if cell["clean"] != "":
        cell["conversion"] = "yes" if source != target else "no"
        if unit is not None:
            prefix = "" if unit["rule"] == "identity" else unit["rule"] + " "
            unit.update(clean=target, state="ok", reason="", rule=prefix + "unit:" + cell["field"])
    return bool(reason and spec.get("on_range") == "exclude")
