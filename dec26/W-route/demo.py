"""Offline demonstration with invented field notes and an editor's proposed replacement."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
from guard import read_source, splice, verify, word_body

HERE = Path(__file__).resolve().parent / 'examples'


def word_sample(hidden=False):
    """A small Word document in memory. The two versions differ by one run property."""
    schema = 'http://schemas.openxmlformats.org'
    content = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'
    hidden_run = '<w:vanish/>' if hidden else ''
    buf = BytesIO()
    with ZipFile(buf, 'w') as doc:
        doc.writestr('[Content_Types].xml', f'''<Types xmlns="{schema}/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/word/document.xml" ContentType="{content}"/>
</Types>''')
        doc.writestr('_rels/.rels', f'''<Relationships xmlns="{schema}/package/2006/relationships">
<Relationship Id="rId1" Type="{schema}/officeDocument/2006/relationships/officeDocument"
Target="word/document.xml"/></Relationships>''')
        doc.writestr('word/document.xml', f'''<w:document xmlns:w="{schema}/wordprocessingml/2006/main">
<w:body><w:p><w:r><w:t>台架测量</w:t></w:r></w:p>
<w:p><w:r><w:t>2.5 V</w:t><w:tab/></w:r>
<w:r><w:rPr><w:b/>{hidden_run}</w:rPr><w:t>未</w:t></w:r>
<w:r><w:t>检出漂移。</w:t><w:br/><w:t>这不能证明等效。</w:t></w:r></w:p>
</w:body></w:document>''')
    return buf.getvalue()


def check_word():
    blocks = word_body(word_sample())
    if blocks != ['台架测量', '2.5 V\t未检出漂移。\n这不能证明等效。']:
        raise RuntimeError('Word 段落、换行或否定词不一致')
    print('\nWord 纯文本转换')
    print(*blocks, sep='\n')
    try:
        word_body(word_sample(hidden=True))
    except ValueError as error:
        if 'vanish' not in str(error):
            raise
        print('把“未”设为隐藏后，转换停止，需要核对原件。')
    else:
        raise RuntimeError('未发现隐藏文字')


def demonstrate():
    field = HERE / 'field.json'
    original = read_source(field, '/稿件/0/段文')
    note = read_source(field, '/来信/0')
    later = read_source(HERE / 'proof.json', '/图~1文/温差/正文~0校')
    source = original['value']
    # One reviewed boundary for this sample only. No automatic sentence detection.
    before = '姑且一说，树下的正午平均气温似乎比开阔地低 0.8 °C，不过这个发现也许毫无价值。'
    proposed = '在连续观测的 3 个晴天里，树下的正午平均气温比开阔地低 0.8 °C。'
    revised = splice(source, before, proposed)
    guards = ['树下', '比开阔地低', '0.8 °C', '未检出', '选点未随机', '不能']
    reject = ['姑且一说', '也许毫无价值']
    report = verify(source, revised, before, guards, reject, change=True)
    print('来信原句')
    print(note['value'])
    print('\n只转格式时保留的初稿')
    print(source)
    print('\n建议替换首句后的整段')
    print(revised)
    print('\n校勘件独立取文')
    print(later['value'])
    print('\n核对依据')
    print(read_source(field, '/观测卡/正午')['value'])
    print(f"原段后 {report['right_locked']} 个字符逐字保留。校勘件改用中位数，不与初稿拼接。")
    probes = [
        ('越界改动', revised.replace('未检出', '检出')),
        ('漏改', source),
        ('保留项变序', revised.replace('树下的正午平均气温比开阔地低 0.8 °C', '0.8 °C 是树下比开阔地低的数值')),
        ('残留退让', '姑且一说，' + revised),
    ]
    for name, candidate in probes:
        try:
            verify(source, candidate, before, guards, reject, change=True)
        except ValueError as error:
            print(f'{name}已拦截，{error}')
        else:
            raise RuntimeError(f'未拦截{name}')
    # A deliberate counterexample. Literal matches alone cannot verify a claim.
    reversed_claim = revised.replace('比开阔地低', '并不比开阔地低')
    verify(source, reversed_claim, before, guards, reject, change=True)
    print('字面核对会漏掉在“比”前加“并不”。须对照有符号的均值之差，退回该候选。')


if __name__ == '__main__':
    demonstrate()
    check_word()
