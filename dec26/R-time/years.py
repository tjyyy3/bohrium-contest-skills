"""Count screened records by work and year. Standard library only."""
import re
from datetime import date as calendar_date
from collections import defaultdict


def _year(value):
    text = str(value).strip()
    if not re.fullmatch(r"[1-9][0-9]{3}(?:-[0-9]{2}(?:-[0-9]{2})?)?", text):
        return None
    try:
        return calendar_date.fromisoformat(text + {4: "-01-01", 7: "-01", 10: ""}[len(text)]).year
    except ValueError:
        return None


def _get(row, column):
    return column(row) if callable(column) else row.get(column)


def _id(value, where):
    if type(value) not in (str, int) or not str(value).strip():
        raise ValueError(f"missing or invalid ID: {where}")
    return str(value).strip()


def audit(rows, span, *, key, date, unit=None, alt=None, topic=None):
    """Pass screened rows. Each selector is a column name or a function of one row."""
    a, b = span
    if any(type(y) is not int or not 1000 <= y <= 9999 for y in (a, b)) or a > b:
        raise ValueError("expected an inclusive (first year, last year)")
    groups = defaultdict(list)
    seen = set()
    for pos, row in enumerate(rows, 1):
        rid = _id(_get(row, key), f"record at position {pos}")
        if rid in seen:
            raise ValueError(f"duplicate record ID: {rid}")
        seen.add(rid)
        work = rid if unit is None else _id(_get(row, unit), f"work for {rid}")
        groups[work].append((rid, row))

    for column in (date, alt, topic):
        if groups and isinstance(column, str) and not any(
            column in row for rs in groups.values() for _, row in rs
        ):
            raise ValueError(f"column absent from all records: {column}")

    flags, conflicts = {}, []
    if topic is not None:
        for work, records in groups.items():
            known = set()
            for rid, row in records:
                value = _get(row, topic)
                if value is not None:
                    if type(value) is not bool:
                        raise ValueError(f"topic needs True/False/None: {rid}")
                    known.add(value)
            if len(known) > 1:
                conflicts.append(work)
            flags[work] = next(iter(known)) if len(known) == 1 else None

    def dates(column):
        assigned, unresolved, missing = {}, {}, []
        for work, records in groups.items():
            years = {}
            for rid, row in records:
                y = _year(_get(row, column))
                if y is None:
                    missing.append(rid)
                else:
                    years[rid] = y
            if len(set(years.values())) == 1:
                assigned[work] = next(iter(years.values()))
            else:
                unresolved[work] = years
        return assigned, unresolved, sorted(missing)

    def table(dated):
        buckets = {y: [] for y in range(a, b + 1)}
        outside = {}
        for work in sorted(dated):
            y = dated[work]
            if a <= y <= b:
                buckets[y].append(work)
            else:
                outside[work] = y
        annual = {}
        for y, works in buckets.items():
            n = len(works)
            row = annual[y] = dict(n=n, works=works)
            if topic is not None:
                hit = [w for w in works if flags[w] is True]
                unsure = [w for w in works if flags[w] is None]
                row.update(hit=hit, unsure=unsure)
                if n:
                    row["share_bounds"] = [len(hit)/n, (len(hit)+len(unsure))/n]
        out = dict(annual=annual, outside=outside)
        first, last = buckets[a], buckets[b]
        if a < b and (first or last):
            delta = len(last) - len(first)
            out["last_minus_first"] = delta
            if first:
                out["omit_first_work"] = delta + 1
            if last:
                out["omit_last_work"] = delta - 1
        return out

    main, unresolved, missing = dates(date)
    out = dict(records={w: sorted(i for i, _ in rs) for w, rs in groups.items()},
               main=table(main), unresolved=unresolved, missing=missing)
    if topic is not None:
        out["topic_conflicts"] = sorted(conflicts)
    if alt is not None:
        other, unknown, absent = dates(alt)
        joint = sorted(main.keys() & other.keys())
        out["paired"] = {
            "n": len(joint),
            "main": table({w: main[w] for w in joint}),
            "alt": table({w: other[w] for w in joint}),
            "moved": {w: [main[w], other[w]] for w in joint if main[w] != other[w]},
            "unresolved_alt": unknown, "missing_alt": absent,
        }
    return out
