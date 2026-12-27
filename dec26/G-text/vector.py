"""Editable flat SVG text with locally subset OpenType web fonts."""
import sys
sys.dont_write_bytecode = True
import base64
import re
from io import BytesIO
from pathlib import Path
from xml.dom import minidom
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
    from fontTools import subset
    from fontTools.ttLib import TTFont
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


def rotation(rec, scale=1):
    x,y,w,h = (v*scale for v in rec['box'])
    return {0: '', 90: f'matrix(0 1 -1 0 {x+w+y} {y-x})',
            180: f'matrix(-1 0 0 -1 {2*x+w} {2*y+h})',
            270: f'matrix(0 -1 1 0 {x-y} {y+h+x})'}[rec['rotate']]


def spans(doc, rec, local_fonts=None):
    for line in rec['lines']:
        for run in line['runs']:
            span = doc.createElementNS(SVG,'tspan')
            family = ('G04Face%d' % run['font'] if local_fonts is None
                      else local_fonts[run['font']]['family'])
            attrs = {'x':run['x'],'y':line['y'],'fill':rec['ink'],'stroke':'none',
                     'font-size':rec['font_px'],'font-family':family+', sans-serif',
                     'text-anchor':'start','font-weight':'normal','font-style':'normal',
                     'dominant-baseline':'alphabetic','letter-spacing':0,'word-spacing':0,
                     'xml:space':'preserve','style':'font-kerning:none;font-variant-ligatures:none'}
            for k,v in attrs.items():
                span.setAttribute(k,str(v))
            span.appendChild(doc.createTextNode(run['text']))
            yield span


def generate(doc,path,fonts,labels,plan):
    require(type(plan.get('embed_allowed')) is bool and 'fonts' in plan, 'set font embedding choice')
    embedded = plan['embed_allowed']
    require(not doc.getElementsByTagName('style') and 'G04Face' not in doc.toxml(), 'SVG CSS conflict')
    for rec in labels:
        node = target(doc,rec)
        require(len(node.childNodes)==1 and node.firstChild.nodeType==node.TEXT_NODE
                and node.firstChild.data == rec['old'], 'original SVG label mismatch')
        node.removeChild(node.firstChild)
        if rec['rotate']:
            node.setAttribute('transform',rotation(rec))
        for span in spans(doc,rec,None if embedded else fonts.info):
            node.appendChild(span)
    css = font_css(fonts.info,labels) if embedded else ''
    if css:
        style = doc.createElementNS(SVG,'style')
        style.appendChild(doc.createTextNode(css))
        doc.documentElement.appendChild(style)
    path.write_bytes(doc.toxml(encoding='utf-8'))


def verify_svg(source,figure,report,plan):
    before,size = parse(source)
    after,actual = parse(figure)
    require(list(size)==report['source_size'] and actual==size, 'viewBox changed')
    embedded = plan['embed_allowed']
    css = font_css(report['fonts'],report['labels']) if embedded else ''
    styles = after.getElementsByTagName('style')
    require(len(styles)==int(bool(css)), 'wrong styles')
    if css:
        require(styles[0].firstChild.data==css and len(styles[0].childNodes)==1, 'font subset mismatch')
        after.documentElement.removeChild(styles[0])
    for rec in report['labels']:
        original = target(before,rec)
        require(len(original.childNodes)==1 and original.firstChild.nodeType==original.TEXT_NODE
                and original.firstChild.data == rec['old'], 'original SVG label mismatch')
        if rec['rotate']:
            matches = [e for e in after.getElementsByTagName('text') if e.getAttribute('id') == rec['id']]
            require(len(matches)==1 and matches[0].getAttribute('transform')==rotation(rec), 'rotation drift')
            matches[0].removeAttribute('transform')
        node = target(after,rec)
        require([c.toxml() for c in node.childNodes]==[s.toxml() for s in spans(before,rec,None if embedded else report['fonts'])],
                'tspan mismatch')
        for c in list(node.childNodes):
            node.removeChild(c)
        node.appendChild(after.createTextNode(rec['old']))
    require(before.toxml()==after.toxml(), 'SVG geometry or original text changed')
    return 'SVG DOM restoration and run positions, ' + ('embedded font subsets' if embedded else 'local font names only')
