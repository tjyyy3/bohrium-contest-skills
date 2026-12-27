"""Read only the authorized manifest. Record each path, including all failures."""
import hashlib
import json
import re
import stat
from collections import Counter, defaultdict
from pathlib import Path, PureWindowsPath

from readers import extract, loads
from quantities import ambiguous, reading


def require(ok, message):
    if not ok:
        raise ValueError(message)


def string(s, name):
    require(isinstance(s, str) and s.strip(), f"{name} must be a nonblank string")
    return s


def strings(items, name):
    require(isinstance(items, list), f"{name} must be a list")
    return [string(s, name) for s in items]


def keys(obj, allowed, required=()):
    require(isinstance(obj, dict), "expected an object")
    unknown = set(obj) - set(allowed.split())
    require(not unknown, f"unknown option(s) {sorted(unknown)}")
    for name in required:
        require(name in obj, f"missing {name}")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, value):
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    data = (text+"\n").encode("utf-8")
    with Path(path).open("xb") as f:
        f.write(data)
    return digest(Path(path).read_bytes())


def relative(name):
    string(name, "path")
    require(not PureWindowsPath(name).anchor and "\\" not in name
            and all(p not in ("", ".", "..") and ":" not in p and "\0" not in p
                    for p in name.split("/")), f"use canonical relative / path: {name!r}")
    return name


def no_link(p):
    st = p.lstat()
    require(not (stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 1024),
            f"link or reparse point at {p.name!r}, supply an authorized real path")
    return st


def source(root, name, folder=False):
    require(stat.S_ISDIR(no_link(root).st_mode), "use an authorized real directory")
    pos = root
    st = root.stat()
    if not (folder and name == "."):
        for part in relative(name).split("/"):
            pos = pos / part
            st = no_link(pos)
    require(stat.S_ISDIR(st.st_mode) if folder else stat.S_ISREG(st.st_mode),
            f"{name}: unexpected file type")
    return pos, st


def validate(plan):
    keys(plan, "files folders terms queries links", ["files"])
    files = plan["files"]
    require(isinstance(files, list), "files must be an explicit list")
    seen = set()
    for item in files:
        d = {"path": item} if isinstance(item, str) else item
        keys(d, "path access id version aliases meta role sha256 copy encoding format pointer decimal", ["path"])
        path = relative(d["path"])
        require(path not in seen, "duplicate manifest path " + path)
        seen.add(path)
        for key in ("id", "version", "role", "encoding", "format"):
            if key in d:
                string(d[key], key)
        strings(d.get("aliases", []), "aliases")
        require(isinstance(d.get("meta", {}), dict), "meta must be an object")
        require(d.get("access", "read") in ("read", "deny", "list"), "invalid access")
        require(type(d.get("copy", False)) is bool, "copy must be boolean")
        require(d.get("decimal", ".") in (".", ","), "decimal must be a dot or comma")
        if "pointer" in d:
            require(d.get("format", Path(path).suffix[1:]).lower() == "json"
                    and string(d["pointer"], "pointer").startswith("/"), "pointer requires a JSON file and / path")
        if "sha256" in d:
            require(re.fullmatch("[0-9a-f]{64}", string(d["sha256"], "sha256")), "expected lowercase SHA-256")
    for name in strings(plan.get("folders", []), "folders"):
        if name != ".":
            relative(name)
    groups = plan.get("terms", [])
    require(isinstance(groups, list), "terms must be synonym groups")
    for group in groups:
        require(len(strings(group, "term group")) >= 2, "supply at least two terms")
    require(isinstance(plan.get("queries", {}), dict), "queries must map IDs to queries")
    require(isinstance(plan.get("links", []), list), "links must be a list")
    for link in plan.get("links", []):
        keys(link, "from to kind basis", ["from", "to", "kind", "basis"])
        for k in ("from", "to", "kind"):
            string(link[k], k)
        proof = link["basis"]
        if isinstance(proof, str):
            string(proof, "basis")
        else:
            keys(proof, "path quote", ["path", "quote"])
            require(string(proof["path"], "basis path") in seen, "basis file not listed")
            string(proof["quote"], "basis quote")
        require(link["from"] in seen and link["to"] in seen and link["from"] != link["to"],
                "a link requires two distinct paths in files")


def problem(exc):
    if isinstance(exc, FileNotFoundError):
        return "missing", "check path and alias, request authorized copy"
    if isinstance(exc, PermissionError):
        return "denied", "request authorized access, do not use a duplicate to bypass"
    if isinstance(exc, UnicodeError):
        return "decode_error", "verify encoding and retry with encoding option"
    if isinstance(exc, ImportError):
        return "unsupported", "check installed PDF tools or inspect rendered pages"
    if isinstance(exc, ValueError) and str(exc).startswith("unsupported"):
        return "unsupported", str(exc)
    detail = str(exc)[:160] if isinstance(exc, (ValueError, LookupError)) else type(exc).__name__
    return "failed", detail + " | inspect original format or obtain a valid export"


def inspect(root, item, index, blocks):
    src = {"path": item} if isinstance(item, str) else item.copy()
    name = src["path"]
    kind = src.get("format", Path(name).suffix[1:]).lower()
    expected = src.pop("sha256", "")
    row = dict(src, doc=f"D{index}", directory=Path(name).parent.as_posix(),
               format=kind, access=src.get("access", "read"), issues=[], units=0)
    if expected:
        row["expected_sha256"] = expected
    if row["access"] != "read":
        row.update(status="restricted", issues=["not opened by policy, request permitted extract"])
        return row
    try:
        p, st = source(root, name)
        data = p.read_bytes()
        row.update(sha256=digest(data), bytes=len(data), mode=oct(stat.S_IMODE(st.st_mode)))
        if expected and row["sha256"] != expected:
            row.update(status="mismatch", issues=["digest differs, reconcile manifest before use"])
            return row
        for block in extract(data, kind, row):
            for part in block["parts"]:
                if row.get("decimal") == "," and part.get("type") != "number":
                    part["decimal"] = ","
                if ambiguous(reading(part["text"], part.get("decimal"))):
                    row["issues"].append(part["at"] + ": ambiguous digit separators, verify numeric convention")
            json.dumps(block, ensure_ascii=False).encode("utf-8")
            row["units"] += 1
            blocks[f"D{index}.{row['units']}"] = block
        if not row["units"] and not row["issues"]:
            row["issues"].append("no searchable text, inspect source")
        row["status"] = ("ok" if not row["issues"] else "partial" if row["units"]
                         else "empty" if not data or not data.strip() else "no_text")
    except Exception as exc:
        status, reason = problem(exc)
        row["status"] = "partial" if row["units"] else status
        row["issues"].append(reason)
    return row


def tree(root, folders, paths):
    result = []
    for name in folders:
        entry = {"path": name}
        try:
            folder, st = source(root, name, folder=True)
            names = sorted(p.relative_to(root).as_posix() for p in folder.iterdir())
            entry.update(status="ok" if names else "empty", mode=oct(stat.S_IMODE(st.st_mode)),
                         children=names, unlisted=[p for p in names if p not in paths
                                                  and p not in folders])
        except (OSError, ValueError) as exc:
            entry["status"], entry["issue"] = problem(exc)
        result.append(entry)
    return result


def block_ids(row):
    return [f"{row['doc']}.{k+1}" for k in range(row["units"])]


def differing(a, b, blocks):
    def body(ref):
        u = blocks[ref]
        return tuple((p.get("key", ""), p["text"]) for p in u["parts"])
    remaining = Counter(body(r) for r in block_ids(b))
    extra = []
    for ref in block_ids(a):
        key = body(ref)
        if remaining[key]:
            remaining[key] -= 1
        else:
            extra.append(ref)
    return extra


def snapshot(root, plan):
    validate(plan)
    blocks = {}
    rows = [inspect(root, item, i, blocks) for i, item in enumerate(plan["files"], 1)]
    paths = {d["path"]: d for d in rows}
    by_hash, aliases = defaultdict(list), defaultdict(list)
    for row in rows:
        if row.get("sha256"):
            by_hash[row["sha256"]].append(row["path"])
        names = [row["path"], Path(row["path"]).name, row.get("id"), *row.get("aliases", [])]
        for name in dict.fromkeys(names):
            if name:
                aliases[name].append(row["path"])
    links = []
    for edge in plan.get("links", []):
        a, b = paths[edge["from"]], paths[edge["to"]]
        rec = edge.copy()
        proof = edge["basis"]
        if isinstance(proof, str):
            rec["verification"] = "declared only"
        else:
            ledger = paths[proof["path"]]
            spots = [{"ref":r, "at":p["at"]} for r in block_ids(ledger)
                     for p in blocks[r]["parts"] if proof["quote"] in p["text"]]
            rec["verification"] = "located" if len(spots) == 1 else "ambiguous" if spots else "unlocated"
            rec["locations"] = spots
            if spots:
                rec["basis_sha256"] = ledger["sha256"]
        if "sha256" in a and "sha256" in b:
            rec["same_bytes"] = a["sha256"] == b["sha256"]
        if a["units"] and b["units"]:
            rec.update(only_from=differing(a, b, blocks), only_to=differing(b, a, blocks))
        links.append(rec)
    folders = tree(root, plan.get("folders", []), paths)
    gaps = (any(row["status"] != "ok" for row in rows)
            or any(f["status"] not in ("ok", "empty") or f.get("unlisted") for f in folders)
            or any(link["verification"] != "located" for link in links))
    state = "no_searchable_units" if not blocks else "partial" if gaps else "indexed"
    return dict(files=rows, folders=folders, material_state=state,
                aliases=dict(aliases), duplicates=[v for v in by_hash.values() if len(v) > 1],
                links=links, blocks=blocks)
