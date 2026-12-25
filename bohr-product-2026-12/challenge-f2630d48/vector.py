"""Editable flat SVG text with locally subset OpenType web fonts."""
import sys
sys.dont_write_bytecode = True
import base64
import re
from io import BytesIO
from pathlib import Path
from xml.dom import minidom
from fontTools import subset
from fontTools.ttLib import TTFont
from caseio import require

SVG = 'http://www.w3.org/2000/svg'


def parse(path):
    s = path.read_text(encoding='utf-8-sig')
    require(not re.search(r'<!DOCTYPE|<!ENTITY|<\?xml-stylesheet',s,re.I), 'unsupported DTD or stylesheet')
    doc = minidom.parseString(s)
    svg = doc.documentElement
    require(svg.tagName == 'svg' and svg.namespaceURI == SVG and not doc.getElementsByTagName('script'),
            'static default-namespace SVG only')
    ids = [e.getAttribute('id') for e in doc.getElementsByTagName('*') if e.hasAttribute('id')]
    require(len(set(ids)) == len(ids), 'duplicate SVG id')
    x,y,w,h = map(float,svg.getAttribute('viewBox').replace(',',' ').split())
    require(x == y == 0 and w.is_integer() and h.is_integer() and min(w,h) > 0, 'need 0 0 W H')
    return doc,(int(w),int(h))


def target(doc, rec):
    matches = [e for e in doc.getElementsByTagName('text') if e.getAttribute('id') == rec['id']]
    require(len(matches)==1, 'missing SVG text id')
    node = matches[0]
    parent = node
    while parent.nodeType == parent.ELEMENT_NODE:
        require(not any(parent.hasAttribute(k) for k in
                        ('transform','style','clip-path','mask','filter','display','visibility','opacity',
                         'rotate','dx','dy','textLength','writing-mode','baseline-shift','direction')),
                'complex SVG positioning')
        parent = parent.parentNode
    return node


def font_css(fonts, labels):
    used = {}
    for rec in labels:
        for line in rec['lines']:
            for run in line['runs']:
                used.setdefault(run['font'],set()).update(run['text'])
    css = []
    for index, chars in sorted(used.items()):
        info = fonts[index]
        with TTFont(BytesIO(Path(info['path']).read_bytes()),fontNumber=info['index'],recalcTimestamp=False) as tt:
            require(not (tt['OS/2'].fsType & 0x030e), 'font embedding restricted')
            options = subset.Options()
            options.recalc_timestamp = False
            sub = subset.Subsetter(options=options)
            sub.populate(text=''.join(sorted(chars)))
            sub.subset(tt)
            buf = BytesIO()
            tt.save(buf)
            kind = 'otf' if tt.sfntVersion == 'OTTO' else 'ttf'
            encoded = base64.b64encode(buf.getvalue()).decode('ascii')
            css.append('@font-face{font-family:G04Face%d;src:url(data:font/%s;base64,%s)}'
                       % (index,kind,encoded))
    return '\n'.join(css)


def spans(doc,rec):
    for line in rec['lines']:
        for run in line['runs']:
            span = doc.createElementNS(SVG,'tspan')
            attrs = {'x':run['x'],'y':line['y'],'fill':rec['ink'],'stroke':'none',
                     'font-size':rec['font_px'],'font-family':'G04Face%d, sans-serif'%run['font'],
                     'text-anchor':'start','font-weight':'normal','font-style':'normal',
                     'dominant-baseline':'alphabetic','letter-spacing':0,'word-spacing':0,
                     'xml:space':'preserve','style':'font-kerning:none;font-variant-ligatures:none'}
            for k,v in attrs.items():
                span.setAttribute(k,str(v))
            span.appendChild(doc.createTextNode(run['text']))
            yield span


def generate(doc,path,fonts,labels,plan):
    require(plan.get('embed_allowed') is True and 'fonts' in plan, 'confirm font permissions')
    require(not doc.getElementsByTagName('style') and 'G04Face' not in doc.toxml(), 'SVG CSS conflict')
    for rec in labels:
        node = target(doc,rec)
        require(len(node.childNodes)==1 and node.firstChild.nodeType==node.TEXT_NODE
                and node.firstChild.data == rec['old'], 'original SVG label mismatch')
        node.removeChild(node.firstChild)
        for span in spans(doc,rec):
            node.appendChild(span)
    css = font_css(fonts.info,labels)
    if css:
        style = doc.createElementNS(SVG,'style')
        style.appendChild(doc.createTextNode(css))
        doc.documentElement.appendChild(style)
    path.write_bytes(doc.toxml(encoding='utf-8'))


def verify_svg(source,figure,report):
    before,size = parse(source)
    after,actual = parse(figure)
    require(list(size)==report['source_size'] and actual==size, 'viewBox changed')
    css = font_css(report['fonts'],report['labels'])
    styles = after.getElementsByTagName('style')
    require(len(styles)==int(bool(css)), 'wrong styles')
    if css:
        require(styles[0].firstChild.data==css and len(styles[0].childNodes)==1, 'font subset mismatch')
        after.documentElement.removeChild(styles[0])
    for rec in report['labels']:
        node = target(after,rec)
        require([c.toxml() for c in node.childNodes]==[s.toxml() for s in spans(before,rec)],
                'tspan mismatch')
        for c in list(node.childNodes):
            node.removeChild(c)
        node.appendChild(after.createTextNode(rec['old']))
    require(before.toxml()==after.toxml(), 'SVG geometry or original text changed')
    return 'SVG DOM restoration, run positions and embedded font subsets'
