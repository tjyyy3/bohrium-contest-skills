"""G03 input integrity, version selection and contract paths."""
import hashlib
import json
import re
from pathlib import Path, PureWindowsPath


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate key: {key}")
        result[key] = value
    return result


def load_json(path):
    def invalid(value):
        raise ValueError(f"invalid JSON number: {value}")

    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      object_pairs_hook=unique, parse_constant=invalid)


def dump(value):
    return json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fresh(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def local(root, name):
    require(isinstance(name, str) and name.strip() and "\\" not in name
            and not PureWindowsPath(name).drive and ":" not in name
            and all(p not in ("", ".", "..") and p == p.rstrip(" .")
                    for p in name.split("/")), f"unsafe relative path: {name!r}")
    root = Path(root).resolve()
    path = root
    for part in name.split("/"):
        path = path / part
        require(not path.is_symlink() and path.resolve().is_relative_to(root),
                f"linked or escaped path: {name}")
    return path


def input_file(root, name):
    require(isinstance(name, str), "missing input path")
    return local(root, name.removeprefix("/input/"))


def output_contract(case):
    require(isinstance(case, dict) and isinstance(case.get("case_id"), str)
            and case["case_id"].strip(), "missing case_id")
    raw = case.get("output_contract")
    require(isinstance(raw, (list, dict)) and raw, "missing output_contract")
    pairs = []
    for key, item in (raw.items() if isinstance(raw, dict) else enumerate(raw)):
        if isinstance(item, dict):
            require(item.get("type", "path") in ("path", "file"), "expected path contract")
            name = item.get("value", item.get("filename", item.get("path", item.get("name"))))
        else:
            name = item
        require(isinstance(name, str) and name, f"missing path for {key}")
        if isinstance(raw, list):
            key = (item.get("key") or item.get("id") if isinstance(item, dict) else None) or Path(name).stem
        require(isinstance(key, str) and key.strip() and key != "case_id", "invalid output key")
        pairs.append((key, name))
    result = unique(pairs)
    names = {name.casefold() for name in result.values()}
    require(len(names) == len(result) and "result.json" not in names, "colliding contract paths")
    require({"figure", "comparison", "changes"} <= result.keys(), "missing G03 output role")
    return result


def field(obj, keys):
    if not isinstance(obj, dict):
        return None
    normalized = {re.sub(r"[\s_-]+", "", key).lower() for key in keys.split()}
    values = [v for k, v in obj.items() if re.sub(r"[\s_-]+", "", k).lower() in normalized
              and v is not None]
    require(not values or all(v == values[0] for v in values), f"conflicting fields: {keys}")
    return values[0] if values else None


CURRENT = "current current_version active active_version latest 当前版本 当前"
SPEC = "specified specified_version base base_version target target_version selected 指定版本 底图版本 选定版本"


def identifier(value):
    if isinstance(value, dict):
        value = field(value, "id version key")
    require(type(value) in (str, int) and str(value).strip(), "missing or invalid version id")
    return str(value).strip()


def normalize_versions(obj):
    raw = field(obj, "versions history items 版本 版本列表")
    if raw is None:
        raw = obj
    versions = {}
    if isinstance(raw, dict):
        entries = []
        for k, v in raw.items():
            if raw is obj and field({k: v}, CURRENT + " " + SPEC) is not None:
                continue
            if isinstance(v, str):
                v = {"file": v}
            require(isinstance(v, dict), f"invalid version entry: {k}")
            require(identifier(v.get("id", k)) == k, f"inconsistent version key: {k}")
            entries.append(dict(v, id=k))
    else:
        require(isinstance(raw, list), "invalid versions list")
        entries = raw
    for item in entries:
        if isinstance(item, str):
            item = {"id": item}
        require(isinstance(item, dict), "expected version object")
        vid = identifier(item.get("id", item.get("version", item.get("key", item.get("name", item.get("标签"))))))
        require(vid.casefold() not in versions, f"duplicate version: {vid}")
        parent = field(item, "parent parent_id based_on base 上一版")
        versions[vid.casefold()] = dict(
            item, id=vid, file=field(item, "file file_path path image filename"),
            parent=identifier(parent) if parent is not None else None,
            confirmed=field(item, "confirmed accepted 已确认"),
            modifications=field(item, "modifications changes summary 修改") or [])
    return dict(versions=list(versions.values()), current=field(obj, CURRENT), specified=field(obj, SPEC))


def task_bases(text, ids):
    # Only explicit base directives count. A historical mention is not a directive.
    token = r"(?:第\s*\d+\s*版|version\s*\d+|[a-zA-Z0-9_][a-zA-Z0-9_.-]*[\w-]|[a-zA-Z0-9]|[\u4e00-\u9fff]+版)"
    literal = "|".join(re.escape(i) for i in sorted(ids, key=len, reverse=True))
    atom = rf"({literal + '|' if literal else ''}{token})(?![a-zA-Z0-9_.-])"
    patterns = [
        rf"(?:请以|使用|采用|选择|以|将|把|用)\s*{atom}\s*(?:作为|为|作)\s*(?:修改)?(?:底图|基准|基础)",
        rf"(?:基于|底图(?:版本)?\s*(?:是|为|[:：=])|based\s+on|base(?:\s+version)?\s*[:=])\s*{atom}",
        rf"\buse\s+{atom}(?:\s+as\s+(?:the\s+)?base|\s+version\b|(?=[,;。\n]|$))",
    ]
    result = set()
    for clause in re.split(r"[，,；;。\n]", text.replace("\x60", "")):
        for pattern in patterns:
            for m in re.finditer(pattern, clause, re.I):
                prefix = clause[:m.start()]
                if re.search(r"(?:不|别|勿|禁止|不得|不要|不可|不能|并非|not|never|don't)\s*(?:再)?$", prefix, re.I):
                    continue
                result.add(m[1])
    return result


def version_report(args):
    info = normalize_versions(load_json(args.versions))
    by_id = {v["id"]: v for v in info["versions"]}
    text = Path(args.task).read_text(encoding="utf-8-sig") if args.task else ""
    directives = task_bases(text, by_id)
    mentions = [i for i in by_id if re.search(r"(?<![a-zA-Z0-9])" + re.escape(i)
                                               + r"(?![a-zA-Z0-9])", text, re.I)]
    warnings = []
    info.update(task_version_mentions=mentions, warnings=warnings,
                task_directives=sorted(directives), recommended_base=None, base_entry=None)
    for v in by_id.values():
        path = input_file(args.input_root, v["file"]) if v["file"] else None
        v.update(resolved_file=str(path) if path else None, exists=bool(path and path.is_file()))

    def match(value):
        value = identifier(value)
        exact = [i for i in by_id if i.casefold() == value.casefold()]
        number = re.fullmatch(r"(?:第|version|v)?\s*(\d+)\s*版?", value, re.I)
        if not exact and number:
            exact = [i for i in by_id if re.fullmatch(r"(?:第|version|v)?\s*" + number[1] + r"\s*版?", i, re.I)]
        require(len(exact) == 1, f"unknown or ambiguous base: {value}")
        return exact[0]

    try:
        if args.select:
            base = match(args.select)
            warnings.append("explicit round selection, verify against the task")
        elif directives:
            choices = {match(d) for d in directives}
            require(len(choices) == 1, "multiple task bases, select the active round explicitly")
            base = choices.pop()
        else:
            require(not (mentions and re.search(r"不|勿|别|禁止|拒绝|排除|\b(?:not|never|avoid|don't)\b", text, re.I)),
                    "possible negated instruction, verify the active round and use --select")
            require(not mentions or (info["specified"] is not None and
                    set(mentions) == {identifier(info["specified"])}), "unresolved task mentions, use --select")
            require(info["specified"] is not None, "no explicit base, confirm and use --select")
            base = match(info["specified"])
        for key in ("specified", "current"):
            if info[key] is not None and identifier(info[key]) != base:
                warnings.append(f"specified base {base} differs from {key}={info[key]}")
        lineage = []
        node = base
        while node is not None:
            require(node in by_id and node not in lineage, f"missing parent or cycle: {node}")
            lineage.append(node)
            node = by_id[node]["parent"]
        entry = by_id[base]
        require(entry["exists"], f"missing version file: {base}")
        path = Path(entry["resolved_file"])
        entry["actual_sha256"] = sha256(path)
        verify_input(path, entry, entry["actual_sha256"])
        info.update(recommended_base=base, base_entry=entry, lineage=lineage[::-1])
    except ValueError as exc:
        warnings.append(str(exc))
    print(dump(info))
    return int(info["recommended_base"] is None)


def verify_input(path, spec, actual):
    if "sha256" in spec:
        require(str(spec["sha256"]).lower() == actual, f"sha256 mismatch: {path}")
    size = spec.get("bytes", spec.get("size"))
    if size is not None:
        require(size == path.stat().st_size, f"size mismatch: {path}")


def inspect_case(args):
    case = load_json(args.case)
    inputs = {}
    report = dict(case_id=case.get("case_id"), title=case.get("title"),
                  output_contract=output_contract(case), input_files=inputs, problems=[])
    raw = case.get("input_files", case.get("inputs", case.get("files", case.get("materials", []))))
    specs = {}
    for key, item in (raw.items() if isinstance(raw, dict) else enumerate(raw)):
        spec = {"path": item} if isinstance(item, str) else item
        require(isinstance(spec, dict), "invalid input declaration")
        name = spec.get("path") or spec.get("file") or spec.get("filename") or spec.get("name") or key
        require(isinstance(name, str) and name not in specs, f"invalid or duplicate input: {name}")
        specs[name] = spec
    for key in ("task_file", "capability_scope"):
        if isinstance(case.get(key), str):
            specs.setdefault(case[key], {})
    for name, spec in specs.items():
        path = input_file(args.input_root, name)
        entry = dict(declared=name, found=path.is_file(), sha256_expected=spec.get("sha256"),
                     bytes_expected=spec.get("bytes"))
        relative = name.removeprefix("/input/")
        require(relative not in inputs, f"duplicate input path: {name}")
        inputs[relative] = entry
        try:
            require(path.is_file(), f"missing: {name}")
            entry.update(bytes=path.stat().st_size, sha256=sha256(path))
            verify_input(path, spec, entry["sha256"])
            if path.name == "versions.json":
                report["versions"] = normalize_versions(load_json(path))
            elif path.name == "task.md":
                report["task_text"] = path.read_text(encoding="utf-8-sig")
            elif path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"):
                from PIL import Image
                with Image.open(path) as im:
                    im.load()
                    entry.update(width=im.width, height=im.height, mode=im.mode, format=im.format)
        except (OSError, ValueError) as exc:
            report["problems"].append(str(exc))
    if args.out:
        fresh(Path(args.out) / "case_brief.md", ("# Case\n\n" + dump(report)).encode())
    print(dump(report))
    return int(bool(report["problems"]))
