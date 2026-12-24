"""Pixel rules and replayable edit receipts. All coordinates are half open."""
import io
import re
from pathlib import Path

import numpy as np
from PIL import Image, PngImagePlugin

from g03_inputs import dump, fresh, load_json, require, sha256


def region(text, size):
    parts = re.split(r"[,; ]+", text.strip())
    require(len(parts) == 4 and all(re.fullmatch(r"\d+", p) for p in parts),
            f"expected four integer coordinates: {text}")
    x, y, r, b = map(int, parts)
    require(0 <= x < r <= size[0] and 0 <= y < b <= size[1], f"region outside image: {text}")
    return x, y, r, b


def raster(path, png=False):
    with Image.open(path) as im:
        require(not png or im.format == "PNG", f"expected PNG: {path}")
        require(getattr(im, "n_frames", 1) == 1, "animated/multiple frames")
        require(im.mode in ("1", "L", "LA", "P", "RGB", "RGBA"), f"unsupported mode: {im.mode}")
        if im.format == "PNG":
            im.fp.seek(24)
            require(im.fp.read(1)[0] <= 8, "16-bit PNG requires a lossless high-depth workflow")
            im.verify()
    with Image.open(path) as im:
        im.load()
        require(im.getexif().get(274, 1) == 1, "resolve orientation before editing")
        alpha = "A" in im.mode or "transparency" in im.info
        converted = im.convert("RGBA" if alpha else "RGB")
        converted.info.pop("transparency", None)
        if im.format == "PNG":
            converted.info["png_text"] = dict(im.text)
        return converted


def metadata(im):
    return {key: im.info[key] for key in ("icc_profile", "dpi", "exif", "gamma", "srgb",
                                         "chromaticity", "png_text")
            if im.info.get(key) is not None and im.info[key] != {}}


def encode(im):
    import struct
    stream = io.BytesIO()
    chunks = PngImagePlugin.PngInfo()
    for key, value in im.info.get("png_text", {}).items():
        chunks.add_text(key, value)
    for name, chunk in (("gamma", b"gAMA"), ("chromaticity", b"cHRM")):
        if name in im.info:
            values = np.atleast_1d(im.info[name])
            chunks.add(chunk, b"".join(struct.pack(">I", round(v * 100000)) for v in values))
    if "srgb" in im.info:
        chunks.add(b"sRGB", bytes([im.info["srgb"]]))
    im.save(stream, "PNG", pnginfo=chunks, **{k: im.info[k] for k in ("dpi", "exif", "icc_profile")
                                             if k in im.info})
    return stream.getvalue()


def stencil(path, size):
    with Image.open(path) as im:
        require(im.format == "PNG" and im.mode in ("1", "L") and im.size == size
                and getattr(im, "n_frames", 1) == 1 and "transparency" not in im.info,
                "mask must be a single full-size opaque grayscale PNG")
        values = np.asarray(im.convert("L"))
        require(np.all((values == 0) | (values == 255)), "mask must be binary")
        return values == 255


def allowed(size, spec, locked=None):
    x, y, r, b = region(spec["region"], size)
    mask = np.zeros(size[::-1], dtype=bool)
    mask[y:b, x:r] = True
    if spec.get("allow_mask"):
        mask &= stencil(spec["allow_mask"], size)
    for protect in spec.get("protect", []):
        l, t, u, v = region(protect, size)
        mask[t:v, l:u] = False
    if spec.get("lock_mask"):
        mask &= ~stencil(spec["lock_mask"], size)
    if locked is not None:
        mask &= ~locked
    require(mask.any(), "no editable pixels after protection")
    return mask


def difference(before, after, mask):
    require(before.size == after.size, "image size mismatch")
    a = np.asarray(before.convert("RGBA"))
    b = np.asarray(after.convert("RGBA"))
    changed = np.any(a != b, axis=2)
    outside = int(np.count_nonzero(changed & ~mask))
    inside = int(np.count_nonzero(changed & mask))
    visible = int(np.count_nonzero(changed & mask & ((a[..., 3] > 0) | (b[..., 3] > 0))))
    same_meta = metadata(before) == metadata(after)
    report = dict(size=list(before.size), changed_pixels=inside + outside,
                  changed_pixels_inside=inside, changed_pixels_outside=outside,
                  changed_pixels_outside_protected=outside, visible_pixels_inside=visible,
                  metadata_unchanged=same_meta, protected_ok=outside == 0 and same_meta,
                  ok=outside == 0 and same_meta and visible > 0)
    if changed.any():
        report["changed_bbox"] = Image.fromarray(changed.astype("uint8")).getbbox()
    return report


def composite(base, spec, mask):
    x, y, r, b = region(spec["region"], base.size)
    area = (r - x, b - y)
    original = base.crop((x, y, r, b))
    if spec.get("source"):
        patch = raster(spec["source"])
        if spec.get("source_region"):
            patch = patch.crop(region(spec["source_region"], patch.size))
        if patch.size != area:
            require(spec.get("resize"), "patch size mismatch, crop or authorize --resize")
            patch = patch.resize(area, Image.Resampling.LANCZOS)
        if spec.get("replace_alpha"):
            require(base.mode == "RGBA", "alpha replacement requires RGBA base")
            patch = patch.convert("RGBA")
        elif patch.mode == "RGBA":
            patch = Image.alpha_composite(original.convert("RGBA"), patch).convert(base.mode)
        else:
            patch = patch.convert(base.mode)
    else:
        color = spec["fill"].lstrip("#")
        require(re.fullmatch(r"#?[0-9a-fA-F]{6}", spec["fill"]), "expected #rrggbb")
        patch = Image.new(base.mode, area, "#" + color)
        if base.mode == "RGBA":
            patch.putalpha(original.getchannel("A"))
    result = base.copy()
    result.paste(patch, (x, y), Image.fromarray(mask[y:b, x:r].astype("uint8") * 255))
    return result


def comparison(before, after):
    w, h = before.size
    gap = max(8, w // 100)
    canvas = Image.new("RGBA", (2 * w + gap, h), "white")
    canvas.paste(before.convert("RGBA"))
    canvas.paste(after.convert("RGBA"), (w + gap, 0))
    for k in ("icc_profile", "srgb", "gamma", "chromaticity"):
        if k in before.info:
            canvas.info[k] = before.info[k]
    return canvas


def same_image(actual, expected, message):
    require(actual.size == expected.size and metadata(actual) == metadata(expected)
            and actual.convert("RGBA").tobytes() == expected.convert("RGBA").tobytes(), message)


def record(path):
    return {"path": str(Path(path).resolve()), "sha256": sha256(path)}


def validate_record(item):
    path = item["path"]
    require(record(path) == item, f"history file changed: {path}")
    return path


def replay(history, final, expected_hash=None):
    """Replay every operation from the first base and compare to each saved revision."""
    if expected_hash:
        require(sha256(history) == expected_hash, "receipt hash mismatch")
    steps = load_json(history)
    require(isinstance(steps, list) and steps, "empty history")
    locked = None
    previous = None
    for step in steps:
        base_path = validate_record(step["base"])
        require(previous is None or step["base"] == previous, "broken parent link")
        base = raster(base_path)
        spec = dict(step["operation"])
        for key in ("source", "allow_mask", "lock_mask"):
            if spec.get(key):
                spec[key] = validate_record(spec[key])
        mask = allowed(base.size, spec, locked)
        after = raster(validate_record(step["out"]), png=True)
        same_image(after, composite(base, spec, mask), "revision differs from replay")
        report = difference(base, after, mask)
        require(report["ok"], f"invalid revision: {report}")
        locked = mask if locked is None else (locked | mask)
        previous = step["out"]
    require(sha256(final) == previous["sha256"], "wrong parent or final revision")
    return steps, locked, report


def edit(args):
    require(Path(args.out).suffix.lower() == ".png", "output must be PNG")
    require(not args.receipt or (not Path(args.receipt).exists() and
                                Path(args.receipt).resolve() != Path(args.out).resolve()),
            "receipt must use a new, separate path")
    require(args.source or not (args.source_region or args.resize or args.replace_alpha),
            "source options require --source")
    require(not args.history or args.receipt, "continue history with a fresh --receipt")
    base = raster(args.base)
    if args.base_sha256:
        require(sha256(args.base) == args.base_sha256.lower(), "base digest mismatch")
    steps, locked = [], None
    if args.history:
        steps, locked, _ = replay(args.history, args.base, args.history_sha256)
    spec = {k: getattr(args, k) for k in ("region", "fill", "source", "source_region", "resize",
                                        "replace_alpha", "allow_mask", "lock_mask", "protect")}
    mask = allowed(base.size, spec, locked)
    result = composite(base, spec, mask)
    report = difference(base, result, mask)
    if not report["ok"]:
        print(dump(report))
        return 1
    for key in ("source", "allow_mask", "lock_mask"):
        if spec.get(key):
            spec[key] = record(spec[key])
    data = encode(result)
    with Image.open(io.BytesIO(data)) as decoded:
        decoded.load()
        decoded.info["png_text"] = dict(decoded.text)
        same_image(decoded, result, "PNG round-trip changed pixels or metadata")
    fresh(args.out, data)
    same_image(raster(args.out, png=True), result, "saved image differs")
    step = dict(base=record(args.base), operation=spec, out=record(args.out))
    report.update(step)
    if args.receipt:
        fresh(args.receipt, dump(steps + [step]).encode())
        report["receipt"] = record(args.receipt)
    print(dump(report))
    return 0


def verify_pair(args, before_path, after_path):
    before, after = raster(before_path), raster(after_path, png=True)
    if args.history:
        require(not (args.mask or args.allow_mask or args.lock_mask or args.protect),
                "history contains its own masks")
        steps, locked, last = replay(args.history, after_path, args.history_sha256)
        expected = steps[0 if args.from_root else -1]["base"]
        require(sha256(before_path) == expected["sha256"], "wrong comparison base")
        report = difference(before, after, locked) if args.from_root else last
        report.update(rounds=len(steps), receipt_sha256=sha256(args.history))
    else:
        require(args.mask and not args.from_root, "verification requires --mask or --history")
        report = difference(before, after, allowed(before.size, dict(vars(args), region=args.mask)))
    return before, after, report


def compare(args):
    before, after, report = verify_pair(args, args.before, args.after)
    if report["ok"] and args.out:
        fresh(args.out, encode(comparison(before, after)))
        report["comparison_image"] = str(args.out)
    print(dump(report))
    return int(not report["ok"])
