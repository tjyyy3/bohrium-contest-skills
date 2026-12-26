"""Read a single-series 16-bit TIFF per row. Keep detector counts until display."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np


@dataclass
class Plane:
    name: str
    nm: float
    raw: np.ndarray

    @property
    def key(self):
        return self.name.strip().casefold()

    @property
    def color(self):
        if self.nm < 490:
            return (0, 0, 1)
        if self.nm < 560:
            return (0, 1, 0)
        if self.nm < 640:
            return (1, 0, 1)
        return (1, 1, 1)


@dataclass
class Row:
    name: str
    um: float
    bits: int
    planes: list[Plane]

    @property
    def shape(self):
        return self.planes[0].raw.shape


def fields(items):
    result = {}
    for key, value in items:
        key = key.rsplit("}", 1)[-1].casefold().replace("_", "")
        if key in result:
            raise ValueError(f"ambiguous field {key}")
        result[key] = value
    return result


def load_json(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=fields)
    if not isinstance(data, dict):
        raise ValueError(f"expected a JSON object in {path.name}")
    return data


def label(value):
    if not isinstance(value, str) or not value.strip() or not value.replace("\u00a0", " ").isprintable():
        raise ValueError("expected a nonempty, single-line label or file name")
    return value


def positive(value):
    number = float(value)
    if isinstance(value, bool) or not math.isfinite(number) or number <= 0:
        raise ValueError(f"invalid positive number {value!r}")
    return number


def integer(value):
    if isinstance(value, bool) or not float(value).is_integer():
        raise ValueError(f"expected an integer, got {value!r}")
    return int(float(value))


def in_um(value, unit):
    size = positive(value)
    unit = str(unit).strip().casefold().replace("μ", "u")
    if unit == "nm":
        return size / 1000
    if unit == "um":
        return size
    raise ValueError(f"unknown length unit {unit!r}")


def resolve_file(directory, names):
    def folded(name):
        return unicodedata.normalize("NFC", name).casefold()

    files = [p for p in directory.iterdir() if p.is_file()]
    for name in names:
        # Compare actual directory entries identically on case-sensitive and
        # case-insensitive systems. Never pick an arbitrary near match.
        exact = next((p for p in files if p.name == name), None)
        if exact is not None:
            return exact
        matches = [p for p in files if folded(p.name) == folded(name)]
        if len(matches) > 1:
            raise ValueError(f"ambiguous file name {name}")
        if matches:
            return matches[0]
    raise FileNotFoundError(f"missing {names[0]}")


def sidecar(path):
    base = re.sub(r"(?i)\.ome$", "", path.stem)
    names = dict.fromkeys([base + ".json", path.stem + ".json", path.name + ".json"])
    candidates = [name for name in names if name.casefold() != "figure.json"]
    meta = load_json(resolve_file(path.parent, candidates))
    channels = meta["channels"]
    if not isinstance(channels, list) or not all(isinstance(c, dict) for c in channels):
        raise ValueError("Channels must be a list of objects")
    return meta, channels, list(range(len(channels)))


def page_map(blocks, count):
    """Map logical channels to physical IFDs, for one Z plane and time point."""
    if not blocks:
        return list(range(count))
    mapping = {}
    for block in blocks:
        if any(integer(block.get(k, 0)) != 0 for k in ("firstz", "firstt")):
            raise ValueError("only one Z plane and time point are supported")
        first = integer(block.get("firstc", 0))
        page = integer(block.get("ifd", 0))
        length = integer(block.get("planecount", 1 if "ifd" in block else count))
        if not 0 < length <= count:
            raise ValueError("invalid OME PlaneCount")
        for k in range(length):
            if first + k in mapping:
                raise ValueError("overlapping OME TiffData")
            mapping[first + k] = page + k
    if sorted(mapping) != list(range(count)) or sorted(mapping.values()) != list(range(count)):
        raise ValueError("OME TiffData must map each channel and page exactly once")
    return [mapping[k] for k in range(count)]


def metadata(description, path):
    if isinstance(description, (list, tuple)):
        description = next((x for x in description if x), "")
    if isinstance(description, bytes):
        description = description.decode("utf-8-sig")
    text = str(description or "").strip("\0 \r\n\t\ufeff")
    if not re.search(r"<(?:[\w.-]+:)?OME\b", text, re.I):
        return sidecar(path)
    # Some TIFF readers interpret UTF-8 tag bytes as Latin-1.
    try:
        text = text.encode("latin1").decode("utf8")
    except UnicodeError:
        pass
    root = ET.fromstring(text)
    pixels = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "Pixels"]
    if len(pixels) != 1:
        raise ValueError("expected exactly one OME Pixels series")
    meta = fields(pixels[0].items())
    channels = [fields(e.items()) for e in pixels[0] if e.tag.rsplit("}", 1)[-1] == "Channel"]
    blocks = [fields(e.items()) for e in pixels[0] if e.tag.rsplit("}", 1)[-1] == "TiffData"]
    return meta, channels, page_map(blocks, len(channels))


def read_row(path, name):
    import numpy as np
    from PIL import Image

    with Image.open(path) as tif:
        if tif.format != "TIFF":
            raise ValueError("expected TIFF")
        meta, channels, pages = metadata(tif.tag_v2.get(270), path)
        count = len(channels)
        if not 1 <= count <= 4 or tif.n_frames != count:
            raise ValueError("expected 1–4 channels with one TIFF page per channel")
        width, height = tif.size
        for key, expected in (("sizex", width), ("sizey", height), ("sizec", count),
                              ("sizez", 1), ("sizet", 1)):
            if key in meta and integer(meta[key]) != expected:
                raise ValueError(f"inconsistent {key}")
        unit = meta.get("physicalsizexunit", "µm")
        um = in_um(meta["physicalsizex"], unit)
        if not 0.065 <= um <= 0.5:
            raise ValueError("pixel width outside 0.065–0.5 µm")
        if "physicalsizey" in meta:
            default_unit = unit if positive(meta["physicalsizey"]) == positive(meta["physicalsizex"]) else "µm"
            y = in_um(meta["physicalsizey"], meta.get("physicalsizeyunit", default_unit))
            if not math.isclose(um, y, rel_tol=1e-6):
                raise ValueError("non-square physical pixels")
        bits = integer(meta.get("significantbits", 16))
        if not 12 <= bits <= 16:
            raise ValueError("SignificantBits must be in 12–16")
        planes = []
        for channel, page in zip(channels, pages):
            title = label(channel["name"])
            wavelength = channel["emissionwavelength"]
            wave_unit = str(channel.get("emissionwavelengthunit", "nm")).strip().casefold()
            nm = positive(wavelength) if wave_unit == "nm" else in_um(wavelength, wave_unit) * 1000
            tif.seek(page)
            if (tif.size != (width, height) or tif.tag_v2.get(258) not in (16, (16,))
                    or tif.tag_v2.get(277, 1) != 1 or tif.tag_v2.get(262) != 1
                    or tif.tag_v2.get(274, 1) != 1 or tif.tag_v2.get(339, 1) not in (1, (1,))):
                raise ValueError(f"page {page} must be upright unsigned 16-bit grayscale (black is zero), same shape")
            raw = np.array(tif, copy=True)
            if raw.shape != (height, width) or raw.dtype.kind not in "iu" or raw.itemsize < 2:
                raise ValueError(f"unexpected decoded data on page {page}")
            if raw.min() < 0 or raw.max() > 65535:
                raise ValueError("pixel count outside unsigned 16-bit storage")
            planes.append(Plane(title, nm, raw.astype(np.uint16, copy=False)))
    if len({p.key for p in planes}) != count:
        raise ValueError("duplicate channel name")
    return Row(name, um, bits, sorted(planes, key=lambda p: p.nm))


def read_case(directory):
    spec = load_json(resolve_file(directory, ["figure.json"]))
    width = positive(spec["widthcm"])
    samples = spec["samples"]
    if width not in (8.3, 17.1) or not isinstance(samples, list) or not 1 <= len(samples) <= 4:
        raise ValueError("expected width_cm 8.3 or 17.1 and 1–4 samples")
    rows = []
    for index, entry in enumerate(samples, 1):
        if not isinstance(entry, dict):
            raise ValueError(f"sample {index} must be an object")
        relative = Path(label(entry["file"]).replace("\\", "/"))
        if relative.is_absolute() or relative.drive or ".." in relative.parts:
            raise ValueError("use file names within the input directory")
        path = resolve_file(directory / relative.parent, [relative.name])
        try:
            row = read_row(path, label(entry["name"]))
        except (KeyError, ValueError, TypeError, ET.ParseError, OSError) as exc:
            raise ValueError(f"sample {index} ({path.name}): {exc}") from exc
        if rows and [p.key for p in row.planes] != [p.key for p in rows[0].planes]:
            raise ValueError(f"sample {index}: incompatible channel names or wavelength order")
        rows.append(row)
    return width, rows


def display_ranges(rows):
    """Pool every count, including zeros. Never compute a per-row stretch."""
    import numpy as np

    limits = []
    for column in zip(*(r.planes for r in rows)):
        data = np.concatenate([p.raw.ravel() for p in column])
        lo, hi = np.percentile(data, [0.1, 99.9])
        low, high = math.floor(lo), math.ceil(hi)
        if high <= low:
            low, high = 0, max(1, int(data.max()))
        limits.append((low, high))
    return limits
