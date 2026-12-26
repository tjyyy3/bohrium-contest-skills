"""Generate two geometric TIFF stacks and check the actual CLI exports."""
import base64
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, TiffImagePlugin

NAMES = ("Green 520", "Magenta 610")
ROWS = (("Grid A", "grid.a.ome.tif", 384, 288, 0.125, 12),
        ("Grid B", "grid.b.TIFF", 320, 378, 0.2, 16))


def make_inputs(folder):
    folder.mkdir()
    arrays = []
    samples = []
    for i, (name, file, width, height, um, bits) in enumerate(ROWS):
        y, x = np.ogrid[:height, :width]
        # Off-centre disks, stripes and a ramp expose swapped or flipped planes.
        green = 80 + 4 * x + 950 * (((y + 2 * x) % 85) < 12)
        pink = 120 + y + 2600 * ((x - width // 3)**2 + (y - height // 3)**2 < 65**2)
        raw = [np.asarray(a // (1 + i), dtype=np.uint16) for a in (green, pink)]
        arrays.append(raw)
        tag = TiffImagePlugin.ImageFileDirectory_v2()
        if i == 0:
            tag[270] = (
                '<OME><Image><Pixels PhysicalSizeX="125" PhysicalSizeXUnit="nm" '
                'SignificantBits="12"><Channel Name="Green 520" EmissionWavelength="520"/>'
                '<Channel Name="Magenta 610" EmissionWavelength="610"/>'
                '<TiffData PlaneCount="2"/></Pixels></Image></OME>'
            )
        else:
            meta = {"physicalSizeX": um,
                    "PhysicalSizeXUnit": "μm", "cHaNnElS": [
                        {"name": NAMES[1], "emissionWavelength": 610},
                        {"NAME": NAMES[0], "EMISSIONWAVELENGTH": 520}]}
            (folder / "grid.b.json").write_text(json.dumps(meta), encoding="utf-8")
        pages = [Image.fromarray(a) for a in (raw if i == 0 else reversed(raw))]
        pages[0].save(folder / file, save_all=True, append_images=pages[1:], tiffinfo=tag)
        samples.append({"name": name, "file": file})
    config = {"width_cm": 8.3, "samples": samples}
    (folder / "figure.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    return arrays


def check(target, arrays):
    def read(name):
        return json.loads((target / name).read_text(encoding="utf-8"))

    def require(condition, part):
        if not condition:
            raise ValueError(f"demo check failed: {part}")

    files = ["figure.svg", "figure.pdf", "figure.png", "figure_info.json"]
    require(read("result.json") == {"status": "success", "outputs": files}, "file list")
    require((target / "figure.pdf").read_bytes().startswith(b"%PDF-"), "PDF header")
    with Image.open(target / "figure.png") as png:
        require(abs(png.width - 8.3 / 2.54 * 300) < 1 and
                all(abs(d - 300) < 0.01 for d in png.info["dpi"]), "PNG settings")
    root = ET.parse(target / "figure.svg").getroot()
    elements = {e.get("id"): e for e in root.iter() if "id" in e.attrib}
    samples = read("figure_info.json")["samples"]
    require(len(samples) == len(ROWS), "rows")
    limits = [(c["display_min"], c["display_max"]) for c in samples[0]["channels"]]
    for k, (lo, hi) in enumerate(limits):
        values = np.concatenate([a[k].ravel() for a in arrays])
        require(lo <= np.median(values) and hi >= np.percentile(values, 99) and hi > lo,
                "pooled display range")
    for i, (sample, raw, truth) in enumerate(zip(samples, arrays, ROWS), 1):
        name, _, width, height, um, bits = truth
        require((sample["name"], sample["pixel_size_um"], sample["bit_depth"]) ==
                (name, um, bits), "calibration")
        channels = sample["channels"]
        require([c["name"] for c in channels] == list(NAMES), "channel order")
        require([(c["display_min"], c["display_max"]) for c in channels] == limits,
                "shared LUT")
        g, m = [np.rint(255 * np.clip((a.astype(float) - lo) / (hi - lo), 0, 1))
                for a, (lo, hi) in zip(raw, limits)]
        references = ((f"img-{i}-1", [g, g, g]), (f"img-{i}-2", [m, m, m]),
                      (f"merge-{i}", [m, g, m]))
        for gid, rgb in references:
            node = elements[gid]
            uri = node.get("{http://www.w3.org/1999/xlink}href")
            with Image.open(io.BytesIO(base64.b64decode(uri.split(",")[1]))) as tile:
                require(tile.size == (width, height), "native size")
                require(np.array_equal(np.asarray(tile.convert("RGB")), np.dstack(rgb)), gid)
        path = elements[f"scalebar-{i}"].find(".//{*}path")
        xs = list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", path.get("d"))))[::2]
        fraction = (max(xs) - min(xs)) / float(elements[f"img-{i}-1"].get("width"))
        text = elements[f"scalelabel-{i}"].find(".//{*}text").text
        require(re.fullmatch(r"[125]0* µm", text), "scale unit")
        measured = width * um * fraction
        require(0.08 <= fraction <= 0.4 and abs(measured / int(text.split()[0]) - 1) < 0.01,
                "scale length")
        print(f"{name}: {bits} bit, {um} µm/px, {text} ({fraction:.2%} of width)")
    print("PASS: 6 embedded images, shared LUTs, 2 scale bars and export headers")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python demo.py <new-directory>")
    folder = Path(sys.argv[1]).resolve()
    if folder.exists():
        sys.exit("Choose a new directory to protect existing files.")
    folder.mkdir(parents=True)
    src, dest = folder / "input", folder / "output"
    original = make_inputs(src)
    subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("make_figure.py")),
                    str(src), str(dest)], check=True, timeout=120)
    check(dest, original)
