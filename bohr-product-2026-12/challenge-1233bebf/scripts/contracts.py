"""Strict JSON, file contracts, and decoded raster checks."""
import hashlib
import json
import math
from pathlib import Path, PurePosixPath

RASTER = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP",
          ".bmp": "BMP", ".tif": "TIFF", ".tiff": "TIFF"}
TYPES = {"string": (str,), "boolean": (bool,), "integer": (int,), "number": (float, int),
         "object": (dict,), "array": (list,)}


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError(f"duplicate key {k!r}")
        result[k] = v
    return result


def finite(value):
    f = float(value)
    if not math.isfinite(f):
        raise ValueError(f"non-finite number {value}")
    return f


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=finite, parse_float=finite)


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def relative(name):
    if (not isinstance(name, str) or not name.strip() or name.startswith("/") or
            ":" in name or "\\" in name or "\0" in name or
            any(p in ("", ".", "..") for p in name.split("/"))):
        raise ValueError(f"expected a relative path inside root: {name!r}")
    return name


def local(root, name):
    path = Path(root)
    for part in relative(name).split("/"):
        path = path / part
        if path.is_symlink():
            raise ValueError(f"linked path: {name}")
    if not path.resolve().is_relative_to(Path(root).resolve()):
        raise ValueError(f"path outside root: {name}")
    return path


def input_paths(case):
    entries = {}
    for key in ("input_files", "inputs", "files", "materials"):
        src = case.get(key, {})
        if not isinstance(src, (dict, list)):
            raise ValueError(f"invalid {key}")
        for name, val in (src.items() if isinstance(src, dict) else enumerate(src)):
            obj = {"path": val} if isinstance(val, str) else val
            if not isinstance(obj, dict):
                raise ValueError(f"invalid input entry {name}")
            path = obj.get("path", obj.get("file", obj.get("filename")))
            if not isinstance(path, str) or not path:
                raise ValueError(f"missing input path {name}")
            if isinstance(src, list):
                name = obj.get("name") or PurePosixPath(path).name
            if name in entries:
                name = path
            if name in entries:
                raise ValueError(f"duplicate input {name}")
            entries[name] = (path, obj.get("sha256"), obj.get("bytes", obj.get("size")))
    for name in ("task_file", "capability_scope"):
        p = case.get(name)
        if isinstance(p, str) and p not in [v[0] for v in entries.values()]:
            if name in entries:
                raise ValueError(f"conflicting {name}")
            entries[name] = (p, None, None)
    return entries


def read_image(path, check_content=False):
    from PIL import Image, ImageChops
    expected = RASTER[path.suffix.lower()]
    try:
        with Image.open(path) as im:
            if im.format != expected:
                raise ValueError(f"expected {expected}, got {im.format}")
            im.verify()
        with Image.open(path) as im:
            im.load()
            if check_content:
                rgba = im.convert("RGBA")
                bg = Image.new("RGBA", im.size, "white")
                visible = Image.alpha_composite(bg, rgba).convert("RGB")
                if not ImageChops.difference(visible, Image.new("RGB", im.size, visible.getpixel((0, 0)))).getbbox():
                    raise ValueError("blank on white")
            return {"format": im.format, "width": im.width, "height": im.height}
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError(f"invalid {expected} {path.name}: {exc}") from exc


def validate_value(field, spec, v):
    kind = spec["type"]
    if kind == "path":
        relative(v)
    elif type(v) not in TYPES[kind] or (kind == "string" and not v.strip()):
        raise ValueError(f"{field} requires {kind}")
    if "value" in spec and json.dumps(v, sort_keys=True) != json.dumps(spec["value"], sort_keys=True):
        raise ValueError(f"{field} must equal {spec['value']!r}")
    if "enum" in spec and v not in spec["enum"]:
        raise ValueError(f"{field} outside enum")


def contract(case):
    if not isinstance(case, dict) or type(case.get("case_id")) not in (str, int) or not str(case["case_id"]).strip():
        raise ValueError("missing or invalid case_id")
    raw = case.get("output_contract")
    if isinstance(raw, list):
        mapping = {}
        for item in raw:
            if isinstance(item, str):
                k = PurePosixPath(item).stem
            elif isinstance(item, dict):
                k = item.get("key", item.get("id"))
            else:
                raise ValueError("invalid output entry")
            if not isinstance(k, str) or k in mapping:
                raise ValueError("missing or duplicate output key")
            mapping[k] = item
        raw = mapping
    if not isinstance(raw, dict) or not raw:
        raise ValueError("missing or unsupported output_contract")
    result, paths = {}, set()
    for field, item in raw.items():
        if not field.strip() or field == "case_id":
            raise ValueError(f"invalid contract key {field!r}")
        if isinstance(item, str):
            item = {"value": item, "type": "path"}
        if not isinstance(item, dict) or type(item.get("required", True)) is not bool:
            raise ValueError(f"invalid descriptor {field}")
        spec = {"type": "path", "required": True, **item}
        kind = spec["type"]
        if kind == "path":
            names = [relative(item[k]) for k in ("value", "filename", "path") if k in item]
            if len(set(names)) != 1 or names[0] in paths or names[0] == "result.json":
                raise ValueError(f"missing, conflicting or duplicate path for {field}")
            spec["value"] = names[0]
            paths.add(names[0])
        elif not isinstance(kind, str) or kind not in TYPES:
            raise ValueError(f"unsupported output type for {field}")
        if "enum" in spec and not isinstance(spec["enum"], list):
            raise ValueError(f"invalid enum {field}")
        if "value" in spec:
            validate_value(field, spec, spec["value"])
        result[field] = spec
    return result


def check_file(path):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"missing or empty output file {path.name}")
    suffix = path.suffix.lower()
    if suffix in RASTER:
        return read_image(path, True)
    if suffix == ".json":
        load_json(path)
    elif suffix in (".md", ".txt") and not path.read_text(encoding="utf-8-sig").strip():
        raise ValueError(f"blank text file {path.name}")
    return {"bytes": path.stat().st_size}
