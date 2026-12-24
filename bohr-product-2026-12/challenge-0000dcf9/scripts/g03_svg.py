"""Recolor one literal SVG fill and verify the exact byte delta."""
import argparse
import re
import sys
from pathlib import Path
from xml.parsers import expat

from g03_inputs import fresh, require, sha256


def recolor(data, target, color):
    data.decode("utf-8")
    require(re.fullmatch(r"#[a-fA-F0-9]{6}", color), "expected #rrggbb")
    require(target.strip() and b"<!DOCTYPE" not in data and b"<!ENTITY" not in data,
            "missing target or unsupported DTD")
    shapes = {"path", "rect", "circle", "ellipse", "polygon", "polyline"}
    ids, stack, spans = set(), [], []
    parser = expat.ParserCreate("utf-8", namespace_separator=" ")

    def start(tag, attrs):
        name = tag.removeprefix("http://www.w3.org/2000/svg ")
        require(name in shapes | {"svg", "g", "text", "tspan", "title", "desc", "line"}
                and (stack or name == "svg"), f"unsupported element: {name}")
        require(not stack or stack[-1] not in shapes or name in ("title", "desc"), "nested graphic")
        stack.append(name)
        for k, v in attrs.items():
            require(k not in ("style", "class") and not k.lower().startswith("on")
                    and "href" not in k.lower() and "url(" not in v.lower(),
                    "unsupported style, link or event")
        if "id" not in attrs:
            return
        key = attrs["id"]
        require(key not in ids, f"duplicate id: {key}")
        ids.add(key)
        if key != target:
            return
        require(name in shapes and all(s in ("svg", "g") for s in stack[:-1]),
                "select an isolated shape")
        old = attrs.get("fill", "")
        require(re.fullmatch(r"#[0-9a-fA-F]{6}", old) and old.lower() != color.lower(),
                "expected different literal solid fill")
        pos = parser.CurrentByteIndex
        opening = re.match(rb"""<(?:[^"'>]|"[^"]*"|'[^']*')*>""", data[pos:])
        require(opening, "cannot isolate tag")
        for attr in re.finditer(rb"""([^\s=]+)\s*=\s*(["'])(.*?)\2""", opening[0], re.S):
            if attr[1] == b"fill" and attr[3] == old.encode():
                spans.append((pos + attr.start(3), pos + attr.end(3)))

    def reject(*args):
        raise ValueError("processing instructions not supported")

    parser.ProcessingInstructionHandler = reject
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda tag: stack.pop()
    parser.Parse(data, True)
    require(len(spans) == 1, "no unique literal fill for target")
    begin, end = spans[0]
    return data[:begin] + color.encode() + data[end:]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--id", required=True)
    p.add_argument("--fill", required=True)
    p.add_argument("--verify", action="store_true")
    args = p.parse_args(argv)
    try:
        expected = recolor(args.base.read_bytes(), args.id, args.fill)
        if not args.verify:
            fresh(args.out, expected)
        require(args.out.read_bytes() == expected, "unexpected SVG delta")
        print(f"base={sha256(args.base)} out={sha256(args.out)}")
        return 0
    except (OSError, ValueError, expat.ExpatError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
