"""Visual work aids for a PNG case. Put these only in a scratch directory."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
from io import BytesIO
from base64 import b64encode
from xml.dom import minidom
from PIL import Image, ImageDraw
from caseio import inputs, read, require
from edit import base_image, rect, validate, restore
from vector import SVG, spans, rotation
from verify import verify


def editable(path, paper, report):
    doc = minidom.getDOMImplementation().createDocument(SVG, 'svg', None)
    root = doc.documentElement
    root.setAttribute('xmlns', SVG)
    root.setAttribute('xmlns:xlink', 'http://www.w3.org/1999/xlink')
    root.setAttribute('viewBox', '0 0 %d %d' % paper.size)
    buf = BytesIO()
    paper.save(buf, format='PNG')
    bg = doc.createElementNS(SVG,'image')
    bg.setAttribute('width',str(paper.width))
    bg.setAttribute('height',str(paper.height))
    bg.setAttribute('xlink:href','data:image/png;base64,' + b64encode(buf.getvalue()).decode())
    root.appendChild(bg)
    for i, rec in enumerate(report['labels'], 1):
        if not rec['lines']:
            continue
        node = doc.createElementNS(SVG,'text')
        node.setAttribute('id', 'label-%d' % i)
        node.setAttribute('data-target',rec['id'])
        if rec['rotate']:
            node.setAttribute('transform', rotation(rec, report['scale']))
        for span in spans(doc, rec, report['fonts']):
            node.appendChild(span)
        root.appendChild(node)
    path.write_bytes(doc.toxml(encoding='utf-8'))


def review(casefile, planfile, work, out=None):
    dest = out if out else work/'proposed'
    _,plan,source,(figure,check,metadata) = inputs(casefile,planfile,dest)
    require(figure.suffix.lower()=='.png','use a native viewer for SVG')
    for other in (casefile.parent, out):
        if other:
            require(not work.resolve().is_relative_to(other.resolve()),'use separate work directory')
    work.mkdir(parents=True,exist_ok=True)
    original = base_image(source,1)
    size = original.size
    validate(plan,size)
    guide = original.copy()
    mask = Image.new('L',size)
    pen = ImageDraw.Draw(guide)
    for b in plan.get('protect',[]):
        x,y,r,d = rect(b,size)
        pen.rectangle((x,y,r-1,d-1),outline='#952ac7',width=2)
    for i, row in enumerate(plan['labels'],1):
        x,y,r,d = rect(row['erase'],size)
        if 'mask' in row:
            with Image.open(row['mask']) as m:
                require(m.size==size and m.mode=='L' and not sum(m.histogram()[1:255]), 'check mask')
                area = m.getbbox()
                require(area and area[0]>=x and area[1]>=y and area[2]<=r and area[3]<=d, 'mask spill')
                mask.paste(255,(0,0,*size),m)
        else:
            mask.paste(255,(x,y,r,d))
        if not row.get('delete'):
            a,b,c,e = rect(row['box'],size)
            pen.rectangle((a,b,c-1,e-1),outline='#058b90',width=2)
        pen.rectangle((x,y,r-1,d-1),outline='#eb5a11')
        pen.text((x,max(0,y-14)),str(i),fill='#b13800',stroke_width=1,stroke_fill='white')
    guide.save(work/'areas.png')
    mask.save(work/'proposed-mask.png')
    print('Review erase (orange), layout (teal), protected (purple). Inspect mask interiors.')
    if not out:
        return
    require(metadata.is_file(), 'verify export first')
    verify(casefile,planfile,out)
    report = read(check)
    scale = report['scale']
    paper = base_image(source,scale)
    with Image.open(figure) as png:
        original = paper.copy()
        for i,row in enumerate(plan['labels'],1):
            a = rect(row['erase'],size,scale)
            b = rect(row['box'],size,scale)
            restore(paper,a,row)
            crop = (max(0,min(a[0],b[0])-12),max(0,min(a[1],b[1])-12),
                    min(paper.width,max(a[2],b[2])+12),min(paper.height,max(a[3],b[3])+12))
            w,h = crop[2]-crop[0],crop[3]-crop[1]
            pair = Image.new('RGBA',(w*2+6,h),'#98a3b0')
            pair.paste(original.crop(crop),(0,0))
            pair.paste(png.crop(crop),(w+6,0))
            pair.save(work/('pair-%03d.png' % i))
    editable(work/'editable.svg',paper,report)
    print('Before / after crops and editable.svg saved for review. Re-render from the plan for delivery.')


if __name__ == '__main__':
    review(*map(Path,sys.argv[1:]))
