"""Read delimited records, resolve keys and persist a reversible cell ledger."""
import csv
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from cells import measure, prepare, require, text_cell

AUDIT = ("source file record line_start line_end column raw_field field raw clean "
         "state reason action rule basis metric token bound unit_in unit_source target factor offset exact conversion "
         "changed disposition group").split()
ROW = "source file record line_start line_end disposition group issues".split()


def load(path):
    def unique(items):
        data = dict(items)
        require(len(data) == len(items), f"{path.name}: repeated JSON key")
        return data
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique,
                      parse_float=str, parse_constant=lambda x: require(False, f"invalid JSON {x}"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream, strict=True)


def source_path(base, name):
    path = (base / name).resolve()
    require(name and not Path(name).is_absolute() and path.is_relative_to(base.resolve()),
            f"expected relative input path: {name}")
    return path


def records(base, table):
    extra = set(table) - {"file", "encoding", "delimiter", "rename", "skip", "defaults"}
    require(not extra, f"unknown table options {sorted(extra)}")
    name = table["file"]
    path = source_path(base, name)
    sep = table.get("delimiter", "\t" if path.suffix.lower() == ".tsv" else ",")
    with path.open(encoding=table.get("encoding", "utf-8-sig"), errors="strict", newline="") as stream:
        reader = csv.reader(stream, delimiter=sep, strict=True)
        skip = table.get("skip", 0)
        require(type(skip) is int and skip >= 0, f"{name}: skip")
        for _ in range(skip):
            next(reader, None)
        header = next(reader, [])
        rename = table.get("rename", {})
        fields = [rename.get(s, s) for s in header]
        require(header and all(s.strip() for s in header + fields), f"{name}: empty table or column name")
        require(len(set(fields)) == len(fields), f"{name}: duplicate/colliding columns")
        require(set(rename) <= set(header), f"{name}: rename references unknown columns")
        require(all("\x00" not in s and "\ufffd" not in s for s in header), f"{name}: damaged header or encoding")
        yield header, fields
        end = reader.line_num
        for record, data in enumerate(reader, 1):
            start, end = end + 1, reader.line_num
            require(len(data) == len(header), f"{name} lines {start}-{end}: expected {len(header)} fields, got {len(data)}")
            require(all("\x00" not in s for s in data), f"{name} line {start}: NUL byte, check encoding")
            yield record, start, end, data


def describe_action(cell):
    actions = []
    if cell.get("conversion") == "yes":
        actions.append("convert_unit")
    if "round_half_even" in cell["rule"].split():
        actions.append("round_half_even")
    if cell["state"] != "ok":
        actions.append("flag_" + cell["state"])
    if cell["raw"] != cell["clean"]:
        if not cell["clean"]:
            actions.append("leave_empty")
        elif cell.get("conversion") != "yes" and "round_half_even" not in actions:
            actions.append("format_number" if "token" in cell else
                           "set_unit" if "unit:" in cell["rule"] else "normalize_text")
    return " ".join(actions) or "retain"


@dataclass
class Row:
    info: dict
    cells: dict
    key: tuple = ()
    disposition: str = "keep"
    group: str = ""
    issues: str = ""

    def cell_records(self):
        for cell in self.cells.values():
            yield {**self.info, **cell, "action": describe_action(cell),
                   "changed": int(cell["raw"] != cell["clean"]),
                   "disposition": self.disposition, "group": self.group}

    def metadata(self):
        return dict(self.info, disposition=self.disposition, group=self.group, issues=self.issues)

    def output(self, measures):
        record = {k: c["clean"] for k, c in self.cells.items()}
        record.update(__source=self.info["source"], __issues=self.issues)
        for field in measures:
            if field in self.cells:
                c = self.cells[field]
                record[field + "__qc"] = c["state"] + (":" + c["reason"] if c["reason"] else "")
                record[field + "__target"] = c["target"]
        return record


def transform(row, config, plans, defaults):
    cells = row.cells
    for cell in cells.values():
        cell["basis"] = config.get("basis", {}).get(cell["field"], "")
        text_cell(cell, config, cell["field"] in plans)
    for field, block in config.get("measures", {}).items():
        if field not in cells or cells[field]["state"] == "invalid":
            continue
        metric = cells[block["by"]]["clean"] if block.get("by") else ""
        spec = plans[field].get(metric)
        if block.get("by") and cells[block["by"]]["state"] != "ok":
            spec = None
        if measure(cells[field], cells.get(block.get("unit_column")), metric, spec, defaults.get(field)):
            row.disposition = "exclude_range"
    keys = config.get("key", [])
    if all(cells[k]["state"] == "ok" for k in keys):
        row.key = tuple(cells[k]["clean"] for k in keys)


def signature(cell):
    if cell is None:
        return None
    # A rounded display or two empty numeric cells cannot establish equality.
    value = cell.get("exact", cell["clean"]) if cell["state"] in ("ok", "outlier") else cell["raw"]
    return (value, cell["state"], cell["reason"], cell.get("target"))


def resolve(rows, config, columns):
    policy = config.get("duplicates", "flag")
    groups, nearby = defaultdict(list), defaultdict(list)
    for row in rows:
        if row.key:
            groups[row.key].append(row)
            if config.get("near", False):
                nearby[tuple(" ".join(v.casefold().split()) for v in row.key)].append(row)
    results = []
    ignored = set(config.get("ignore_compare", []))
    for key, members in groups.items():
        if len(members) < 2:
            continue
        group = "G" + str(len(results) + 1)
        differences = [f for f in columns if f not in ignored and
                       len({signature(r.cells.get(f)) for r in members}) > 1]
        raw = {tuple((k, v["raw_field"], v["raw"], v.get("unit_in")) for k, v in sorted(r.cells.items()))
               for r in members}
        kind = "conflict" if differences else ("exact" if len(raw) == 1 else "equivalent")
        first = None
        for row in members:
            row.group = group
            if row.disposition == "keep":
                if first is None:
                    first = row.info["source"]
                elif (policy == "first" or (policy == "first_equal" and not differences)
                      or (policy == "first_exact" and kind == "exact")):
                    row.disposition = "exclude_duplicate"
        results.append({"group": group, "key": list(key), "kind": kind, "differences": differences,
                        "members": [r.info["source"] for r in members], "policy": policy,
                        "kept": [r.info["source"] for r in members if r.disposition == "keep"]})
    candidates = [[r.info["source"] for r in rs] for rs in nearby.values() if len({r.key for r in rs}) > 1]
    kinds = {g["group"]: g["kind"] for g in results}
    maybes = {s for group in candidates for s in group}
    for row in rows:
        flags = [f + ":" + c["state"] + ":" + c["reason"] for f, c in row.cells.items() if c["state"] != "ok"]
        if config.get("key") and not row.key:
            flags.append("key_unresolved")
        if row.group:
            flags.append(row.group + ":" + kinds[row.group])
        if row.info["source"] in maybes:
            flags.append("possible_duplicate")
        row.issues = " | ".join(flags)
    return {"groups": results, "near_review_only": candidates}


def process(base, config, out):
    tables = config["tables"]
    require(tables and len({t["file"] for t in tables}) == len(tables), "supply distinct source files")
    columns, layout, rows = [], [], []
    measures = config.get("measures", {})
    reserved = ["__source", "__issues"] + [f + tail for f in measures for tail in ("__qc", "__target")]
    for n, t in enumerate(tables, 1):
        stream = records(base, t)
        header, fields = next(stream)
        for f in fields:
            if f not in columns:
                columns.append(f)
        required = set(config.get("key", [])) | set(config.get("required", []))
        for f, spec in measures.items():
            if f in fields:
                required.update(spec[k] for k in ("unit_column", "by") if k in spec)
        require(not required - set(fields), f"{t['file']}: missing columns {sorted(required-set(fields))}")
        require(set(t.get("defaults", {})) <= set(fields), f"{t['file']}: unknown default column")
        count = 0
        for count, start, end, data in stream:
            info = dict(source=f"s{n}:{count}", file=t["file"], record=count, line_start=start, line_end=end)
            cells = {f: dict(column=i, raw_field=raw, field=f, raw=value, state="ok", reason="", target="")
                     for i, (f, raw, value) in enumerate(zip(fields, header, data), 1)}
            rows.append(Row(info, cells))
        layout.append({"file": t["file"], "header": header, "fields": fields, "rows": count})
    require(not set(columns) & set(reserved), "reserved output column collision")
    plans = prepare(config, columns)
    defaults = {t["file"]: t.get("defaults", {}) for t in tables}
    for row in rows:
        transform(row, config, plans, defaults[row.info["file"]])
    duplicate_info = resolve(rows, config, columns)
    save(out / "groups.json", duplicate_info)
    write_csv(out / "ledger.csv", AUDIT, (c for row in rows for c in row.cell_records()))
    write_csv(out / "rows.csv", ROW, (row.metadata() for row in rows))
    for keep, name in ((True, "cleaned.csv"), (False, "excluded.csv")):
        write_csv(out / name, columns + reserved,
                  (r.output(measures) for r in rows if (r.disposition == "keep") == keep))
    return layout
