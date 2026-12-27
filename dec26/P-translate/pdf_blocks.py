"""Optional, local PyMuPDF adapter. Keep page provenance even for empty pages."""
import argparse
import json
from pathlib import Path
import re


def pages(value, count):
    if not value:
        return set()
    ids = set()
    for item in value.split(","):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", item.strip())
        if not m:
            raise ValueError("页序示例 1,3-5")
        a, b = int(m[1]), int(m[2] or m[1])
        if not 1 <= a <= b <= count:
            raise ValueError(f"页序超出 1 至 {count} 或顺序不合法")
        ids.update(range(a, b + 1))
    return ids


def two_columns(blocks, mid):
    """Left then right, between full-width blocks. Only for a confirmed layout."""
    left, right = [], []
    for b in blocks:
        if b[0] < mid < b[2]:
            yield from left
            yield from right
            left, right = [], []
            yield b
        elif b[2] <= mid:
            left.append(b)
        else:
            right.append(b)
    yield from left
    yield from right


def extract(pdf, folder, selection, columns, render):
    import pymupdf

    output = {"file": pdf.name, "pages": [], "blocks": []}
    with pymupdf.open(pdf) as doc:
        if not doc.is_pdf or doc.needs_pass:
            raise ValueError("需要可读取的未加密 PDF，请核对授权和原文件")
        selected = pages(selection, len(doc)) if selection else set(range(1, len(doc) + 1))
        double = pages(columns, len(doc))
        if not double.issubset(selected):
            raise ValueError("--two 中的页须在处理范围内")
        folder.mkdir(parents=True, exist_ok=True)
        for n in sorted(selected):
            page = doc[n - 1]
            notes = []
            blocks = [b for b in page.get_text("blocks", sort=True) if b[6] == 0 and b[4].strip()]
            if page.rotation:
                notes.append("有旋转，核对方向及坐标")
            if n in double:
                if page.rotation:
                    raise ValueError(f"PDF 第 {n} 页有旋转，请人工核对栏序，不应用 --two")
                blocks = list(two_columns(blocks, page.rect.width / 2))
                notes.append("已按双栏重排，请按页图查跨栏块和脚注")
            if not blocks:
                notes.append("没有可提取正文，核实是否空页或扫描页")
            if any("\ufffd" in b[4] for b in blocks):
                notes.append("存在替换字符，回看页图")
            if page.get_images():
                notes.append("有嵌入图像，图中内容需单独检查")
            record = {"pdf_page": n, "rotation": page.rotation, "notes": notes, "ids": []}
            if render:
                filename = f"page-{n:04d}.png"
                page.get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6), alpha=False).save(str(folder / filename))
                record["image"] = filename
            for b in blocks:
                pid = f"P{len(output['blocks']) + 1}"
                record["ids"].append(pid)
                output["blocks"].append(dict(id=pid, pdf_page=n, bbox=list(b[:4]), text=b[4].strip()))
            output["pages"].append(record)
            print(f"PDF {n}　{len(blocks)} 块", "；".join(notes))
    (folder / "blocks.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("原文索引请用 blocks.json::/blocks/*/text，页图与坐标须对照原件复核")
    return output


def main():
    cli = argparse.ArgumentParser(description="可选 PDF 辅助取字，不做 OCR，不判断段落是否完整")
    cli.add_argument("pdf", type=Path)
    cli.add_argument("folder", type=Path, help="工作目录，写入 blocks.json 和可选页图")
    cli.add_argument("--pages", help="PDF 页序，从 1 起，如 2,4-7；默认全篇")
    cli.add_argument("--two", help="明确确认是等宽双栏的页序，如 4-7")
    cli.add_argument("--render", action="store_true", help="保留选中页的 PNG")
    args = cli.parse_args()
    try:
        extract(args.pdf, args.folder, args.pages, args.two, args.render)
    except ImportError:
        cli.error("本环境没有可用的 pymupdf。改用已有 PDF 阅读器或其他取字工具，仍需核对原页。")
    except (ValueError, OSError, RuntimeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
