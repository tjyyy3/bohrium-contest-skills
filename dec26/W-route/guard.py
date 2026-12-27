"""Read a selected source, splice one authorized span or compare a candidate. No writes."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
import zipfile


def word_body(raw, at=''):
    """Represent simple body text as ordered paragraphs and table rows of cells."""
    tag = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    with zipfile.ZipFile(io.BytesIO(raw)) as doc:
        if 'word/document.xml' not in doc.namelist():
            raise ValueError('找不到 Word 正文')
        body = ET.fromstring(doc.read('word/document.xml')).find(tag + 'body')
        styles = (ET.fromstring(doc.read('word/styles.xml'))
                  if 'word/styles.xml' in doc.namelist() else None)
    if body is None:
        raise ValueError('无法读取正文结构')

    def children(node, allowed):
        for child in node:
            if child.tag not in {tag + s for s in allowed}:
                raise ValueError('Word 不支持的结构 ' + child.tag.split('}')[-1])
            yield child, child.tag[len(tag):]

    blocks = [(x, k) for x, k in children(body, {'p', 'tbl', 'sectPr', 'bookmarkStart', 'bookmarkEnd'})
              if k in ('p', 'tbl')]
    if at:
        if not at.startswith('/'):
            raise ValueError('Word 正文用 /块号 定位')
        key, sep, tail = at[1:].partition('/')
        blocks = [pointer(blocks, '/' + key)]
        # Validate the whole selected paragraph or table, even for one cell.
        body = ET.Element(tag + 'body')
        body.append(blocks[0][0])

    # Include applied and inherited styles. An invisible negation can reverse a finding.
    trees = [body]
    if styles is not None:
        trees.extend(styles.findall(tag + 'docDefaults'))
        index = {item.get(tag + 'styleId'): item for item in styles.findall(tag + 'style')}
        needed = {e.get(tag + 'val') for e in body.iter()
                  if e.tag in (tag + 'rStyle', tag + 'pStyle', tag + 'tblStyle')}
        active_types = {'paragraph', 'character'}
        if body.find('.//' + tag + 'tbl') is not None:
            active_types.add('table')
        needed.update(k for k, item in index.items()
                      if item.get(tag + 'type') in active_types
                      and item.get(tag + 'default') in ('1', 'true', 'on'))
        seen = set()
        while needed:
            key = needed.pop()
            if key in seen:
                continue
            seen.add(key)
            if key not in index:
                raise ValueError('Word 引用的样式缺失，请核对原件')
            style = index[key]
            trees.append(style)
            base = style.find(tag + 'basedOn')
            if base is not None:
                needed.add(base.get(tag + 'val'))
    for tree in trees:
        for element in tree.iter():
            name = element.tag.split('}')[-1]
            if name in {'vanish', 'webHidden', 'specVanish', 'strike', 'dstrike', 'caps', 'smallCaps'}:
                if element.get(tag + 'val') in ('0', 'false', 'off'):
                    continue
            elif name not in {'del', 'ins', 'moveTo', 'moveFrom', 'delText', 'fldChar',
                              'fldSimple', 'instrText', 'drawing', 'pict', 'object', 'oMath',
                              'sym', 'footnoteReference', 'endnoteReference', 'vertAlign',
                              'numPr', 'vMerge', 'hMerge', 'gridSpan', 'txbxContent',
                              'sdt', 'altChunk', 'rPrChange', 'pPrChange'}:
                continue
            raise ValueError(f'Word 含 {name}，请核对原件或取得定稿文本')
    ignore = {'pPr', 'rPr', 'proofErr', 'bookmarkStart', 'bookmarkEnd',
              'lastRenderedPageBreak', 'commentRangeStart', 'commentRangeEnd',
              'commentReference', 'permStart', 'permEnd'}

    def paragraph(node):
        parts = []
        for child, name in children(node, ignore | {'p', 'r', 'hyperlink', 't', 'tab', 'br', 'cr', 'noBreakHyphen'}):
            if name in ignore:
                continue
            if name == 't':
                parts.append(child.text or '')
            elif name in ('br', 'cr'):
                if child.get(tag + 'type', 'textWrapping') != 'textWrapping':
                    raise ValueError('请核对分页或分栏位置')
                parts.append('\n')
            elif name in ('tab', 'noBreakHyphen'):
                parts.append('\t' if name == 'tab' else '\u2011')
            else:
                parts.append(paragraph(child))
        return ''.join(parts)

    def table(node):
        rows = []
        for tr, kind in children(node, {'tr', 'tblPr', 'tblGrid'}):
            if kind != 'tr':
                continue
            row = []
            for tc, item in children(tr, {'tc', 'trPr', 'tblPrEx'}):
                if item == 'tc':
                    row.append([paragraph(p) for p, sub in children(tc, {'tcPr', 'p'}) if sub == 'p'])
            rows.append(row)
        return rows

    content = [paragraph(x) if kind == 'p' else table(x) for x, kind in blocks]
    return pointer(content[0], sep + tail) if at else content


def distinct(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('JSON 键重复，无法唯一定位')
        result[key] = value
    return result


def pointer(value, path):
    if path == '':
        return value
    if not path.startswith('/') or re.search(r'~(?![01])', path):
        raise ValueError('路径应为 JSON Pointer')
    for part in path[1:].split('/'):
        key = part.replace('~1', '/').replace('~0', '~')
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and re.fullmatch(r'0|[1-9][0-9]*', key) and int(key) < len(value):
            value = value[int(key)]
        else:
            raise ValueError('未定位到指定节点，请核对版次及路径')
    return value


def decode_text(raw):
    text = raw.decode('utf-8-sig')
    if '\x00' in text:
        raise ValueError('需要 UTF-8 文本')
    return text


def read_source(path, at=''):
    path = Path(path)
    raw = path.read_bytes()
    kind = path.suffix.lower()
    if kind == '.docx':
        value = word_body(raw, at)
    elif kind == '.json':
        value = json.loads(decode_text(raw), object_pairs_hook=distinct)
    elif kind in ('.md', '.txt', '.tex', ''):
        value = decode_text(raw)
    else:
        raise ValueError('仅支持 UTF-8 TXT/MD/TEX/JSON 和简单 DOCX')
    # The same paragraph label in two different files is not a version.
    stamp = hashlib.sha256(raw + b'\x00' + at.encode('utf-8')).hexdigest()
    result = {'file': path.name, 'at': at, 'stamp': stamp, 'value': value if kind == '.docx' else pointer(value, at)}
    if kind == '.docx':
        result['notice'] = ('仅核所选正文块。' if at else '仅正文文本层和简单表格。') + '核对原件的格式、样式编号、批注、页眉页脚及链接。'
    return result


def require_text(value):
    if not isinstance(value, str):
        raise ValueError('请选择一个文本节点')
    return value


def span_of(text, literal):
    if not literal:
        raise ValueError('授权片段为空')
    start = text.find(literal)
    if start < 0 or text.find(literal, start + 1) >= 0:
        raise ValueError('授权片段不存在或不唯一，请缩小来源节点或核准更长边界')
    return start, start + len(literal)


def between(text, first, last):
    """Include both unique, ordered markers. No guessed sentence or paragraph splits."""
    left, after_first = span_of(text, first)
    before_last, right = span_of(text, last)
    if after_first > before_last:
        raise ValueError('首尾短语顺序颠倒或重叠')
    return text[left:right]


def occurrences(text, anchors):
    # Include overlapping occurrences. Compare the order, not absolute offsets.
    hits = [(m.start(), key) for key in anchors
            for m in re.finditer('(?=' + re.escape(key) + ')', text)]
    return [key for _, key in sorted(hits)]


def verify(source, candidate, span=None, keep=(), drop=(), change=False):
    """Verify exact outside text. A guard is a literal chosen after reading the evidence."""
    require_text(source)
    require_text(candidate)
    if span is None:
        if source != candidate:
            raise ValueError('与原件不一致')
        start = end = 0
    else:
        start, end = span_of(source, span)
        tail = len(source) - end
        if (len(candidate) < start + tail or candidate[:start] != source[:start]
                or candidate[len(candidate) - tail:] != source[end:]):
            raise ValueError('授权外字符或位置改变')
    if change and source == candidate:
        raise ValueError('指定需改，候选却与原文相同')
    keep = set(keep)
    for anchor in sorted(keep):
        if not anchor or anchor not in source:
            raise ValueError('原文无此保留项 ' + repr(anchor))
    if occurrences(source, keep) != occurrences(candidate, keep):
        raise ValueError('保留项缺失、次数或相对位置改变')
    for anchor in drop:
        if not anchor or span is None or anchor not in span:
            raise ValueError('待删项不在授权片段内')
        if anchor in candidate[start:len(candidate) - (len(source) - end)]:
            raise ValueError('授权区仍有指定待删项 ' + repr(anchor))
    return {'left_locked': start, 'right_locked': len(source) - end,
            'changed': source != candidate}


def splice(source, span, replacement):
    start, end = span_of(require_text(source), span)
    return source[:start] + replacement + source[end:]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    for mode in ('show', 'copy', 'patch', 'check'):
        p = modes.add_parser(mode)
        p.add_argument('file', type=Path)
        p.add_argument('--at', default='', help='JSON Pointer，用于 JSON 或 Word 正文树')
        if mode != 'show':
            p.add_argument('--stamp', required=True, help='show 返回的源版本与位置标识')
            area = p.add_mutually_exclusive_group(required=mode == 'patch')
            area.add_argument('--between', nargs=2, metavar=('FIRST', 'LAST'),
                              help='唯一首尾短语，包含两端，复制或限定可改范围')
            if mode != 'copy':
                area.add_argument('--span', help='唯一、连续、获准修改的原文')
        if mode in ('patch', 'check'):
            p.add_argument('--keep', action='append', default=[], help='需按原顺序和次数保留的原文字串，可重复')
            p.add_argument('--drop', action='append', default=[], help='需从授权段中去除的原文字串，可重复')
            p.add_argument('--change', action='store_true', help='明确需要实改时启用')
        if mode == 'patch':
            edits = p.add_mutually_exclusive_group(required=True)
            edits.add_argument('--to', help='替换文本')
            edits.add_argument('--from-file', type=Path, help='只含替换片段的 UTF-8 文件')
        if mode == 'check':
            p.add_argument('candidate', type=Path, help='完整候选文本，UTF-8，无额外包装')
    args = parser.parse_args(argv)
    ref = read_source(args.file, args.at)
    if args.mode == 'show':
        print(json.dumps(ref, ensure_ascii=False, indent=2, allow_nan=False))
        return
    if ref['stamp'] != args.stamp:
        raise ValueError('来源或位置已变化，请重新核对授权')
    source = require_text(ref['value'])
    selected = between(source, *args.between) if args.between else None
    if args.mode == 'copy':
        candidate = selected if selected is not None else source
    else:
        span = selected if selected is not None else args.span
        if args.mode == 'patch':
            edited = args.to if args.from_file is None else decode_text(args.from_file.read_bytes())
            candidate = splice(source, span, edited)
        else:
            candidate = decode_text(args.candidate.read_bytes())
        report = verify(source, candidate, span, args.keep, args.drop, args.change)
        if args.mode == 'check':
            print(json.dumps(report, ensure_ascii=False))
            return
    sys.stdout.buffer.write(candidate.encode('utf-8'))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, ET.ParseError, zipfile.BadZipFile,
            NotImplementedError, RuntimeError) as error:
        sys.exit('停止核对，' + str(error))
