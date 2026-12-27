"""Local scientific corpus reader. Keep supplied IDs and the printable source together."""
import csv
import hashlib
import io
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

DOC_IDS = ('source_document_id', 'document_id', 'doc_id', 'paper_id')
PAR_IDS = ('paragraph_id', 'para_id', 'pid', 'block_id', 'passage_id')
DOCS = ('documents', 'source_documents', 'papers', 'corpus', 'sources')
BLOCKS = ('paragraphs', 'blocks', 'sections', 'passages', 'pages', 'chunks')
TEXT = ('text', 'content', 'paragraph_text', 'body', 'paragraph', 'markdown', 'body_text')
PATHS = ('path', 'file', 'file_path', 'filename', 'relative_path', 'source_path', 'document_path')
LINKS = ('version_of','is_version_of','supersedes','replaces')
GROUPS = ('study_id','family_id','version_group','study_family')
META = ('version', 'doi', 'title', 'year')+GROUPS+LINKS
FORMATS = {'.json', '.jsonl', '.ndjson', '.txt', '.md', '.csv', '.tsv', '.pdf', '.docx', '.xml', '.html', '.htm'}

def first(m, keys, default=None):
    return next((m[k] for k in keys if k in m and m[k] is not None and m[k] != ''), default)

def items(x):
    return x if isinstance(x, list) else ([] if x is None else [x])

def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def name(x):
    return first(x, ('name', 'field', 'key', 'id', 'field_id', 'dimension', 'label')) if isinstance(x, dict) else x

def render(v):
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        return '\n'.join(f'{k}: {render(x)}' for k,x in v.items() if x is not None)
    return json.dumps(v, ensure_ascii=False)

def document(meta, path, origin):
    ident = first(meta, DOC_IDS + ('id',))
    return {'source_document_id': ident if ident is not None else path,
            'id_origin': origin if ident is not None else 'local_path',
            'path': path, 'metadata': {k:meta[k] for k in META if k in meta},
            'paragraphs': [], 'issues': []}

def add(doc, pid, text, where, page=None):
    if not text.strip():
        return
    p = {'paragraph_id': pid if pid is not None else '@'+where, 'text':text,
         'locator':where, 'id_origin':'supplied' if pid is not None else 'local'}
    if page is not None:
        p['page'] = page
    doc['paragraphs'].append(p)

def lines(doc, raw, page=None, start=1):
    lead = '' if page is None else f'p{page}.'
    current = None
    for i, rawline in enumerate(raw.splitlines(),start):
        t = rawline.strip()
        if not t:
            continue
        md = re.fullmatch(r'(?i)[#*\s]*(source_document_id|document_id|doc_id|paper_id|study_id|version|doi|family_id|version_group|study_family|version_of|is_version_of|supersedes|replaces)\s*[:：=]\s*(.+)',t)
        if md:
            k, v = md[1].lower(),md[2].strip()
            if k in DOC_IDS:
                if doc['id_origin'] != 'local_path' and str(doc['source_document_id']) != v:
                    doc['issues'].append('source_document_id mismatch: '+v)
                doc['source_document_id'],doc['id_origin']=v,'source'
            else:
                doc['metadata'][k]=v
        marker = re.match(r'^(?:#+\s*)?(?:\[(?:paragraph_id\s*[:=]\s*)?([^\]]{1,100})\]|(?:paragraph_id|para_id|段落编号)\s*[:：=]\s*([^\s|,;]+)|([Pp]\d[\w.:-]*?)[:：])\s*(.*)$',t,re.I)
        where = lead+'L'+str(i)
        if marker:
            current = next(x for x in marker.groups()[:3] if x is not None)
            add(doc,current,t,where,page)
        elif current is not None:
            doc['paragraphs'][-1]['text'] += '\n'+rawline
        else:
            add(doc,None,rawline,where,page)

def blocks(doc, x, loc, page=None, inherited=None):
    if isinstance(x,list):
        for i,b in enumerate(x):
            blocks(doc,b,f'{loc}[{i}]',page)
    elif isinstance(x,dict):
        own=first(x,DOC_IDS)
        if own is not None and str(own)!=str(doc['source_document_id']):
            doc['issues'].append(f'{loc}: paragraph belongs to another source ({own}); inspect original')
            return
        pid = first(x,PAR_IDS+('id',),inherited)
        page = first(x,('page','page_number','page_no'),page)
        nested = [k for k in BLOCKS if isinstance(x.get(k),(dict,list))]
        if not nested and pid is None and not any(k in x for k in TEXT):
            for k,v in x.items():
                blocks(doc,v,loc+'.'+k,page,k)
            return
        record = {k:v for k,v in x.items() if k not in nested+list(PAR_IDS+DOC_IDS+('id',))}
        if record:
            text='\n'.join(render(v) if k in TEXT else f'{k}: {render(v)}' for k,v in record.items())
            add(doc,pid,text,loc,page)
        for k in nested:
            blocks(doc,x[k],loc+'.'+k,page)
    else:
        add(doc,inherited,render(x),loc,page)

def structured(x, path, hint, loc='$'):
    if isinstance(x,dict):
        for field in BLOCKS:
            seq=x.get(field)
            if (isinstance(seq,list) and first(x,DOC_IDS) is None and
                any(isinstance(v,dict) and first(v,DOC_IDS) is not None for v in seq)):
                return structured(seq,path,hint,loc+'.'+field)
        if x and not any(k in x for k in DOCS+DOC_IDS+BLOCKS+TEXT+PAR_IDS) and all(
                isinstance(v,dict) and any(k in v for k in BLOCKS+PAR_IDS) for v in x.values()):
            return [d for k,v in x.items() for d in structured({'source_document_id':k,**v},path,{},loc+'.'+k)]
        for key in DOCS:
            if isinstance(x.get(key),(list,dict)) and not any(k in x for k in BLOCKS+PAR_IDS):
                data=x[key]
                if isinstance(data,dict) and any(k in data for k in DOC_IDS+DOCS+BLOCKS):
                    return structured(data,path,hint,loc+'.'+key)
                if isinstance(data,dict):
                    data=[{'source_document_id':i,**(v if isinstance(v,dict) else {'paragraphs':v})} for i,v in data.items()]
                return structured(data,path,hint,loc+'.'+key)
    if isinstance(x,list):
        if any(isinstance(v,dict) and any(k in v for k in BLOCKS) for v in x):
            return [d for i,v in enumerate(x) for d in structured(v,path,hint,f'{loc}[{i}]')]
        grouped={}
        for i,v in enumerate(x):
            ident=first(v,DOC_IDS) if isinstance(v,dict) else None
            if ident not in grouped:
                meta={**hint,**({'source_document_id':ident} if ident is not None else {})}
                if isinstance(v,dict):
                    meta.update({k:v[k] for k in META if k in v})
                grouped[ident]=document(meta,path,'source' if ident is not None else 'manifest')
            blocks(grouped[ident],v,f'{loc}[{i}]')
        return list(grouped.values())
    if not isinstance(x,dict):
        raise ValueError('expected document object or array')
    if any(k in x for k in PAR_IDS):
        return structured([x],path,hint,loc)
    meta={**hint,**x}
    if isinstance(x.get('metadata'),dict):
        meta.update(x['metadata'])
    src=first(x,DOC_IDS+('id',))
    if src is not None:
        meta['source_document_id']=src
    doc=document(meta,path,'source' if src is not None else 'manifest')
    expected=first(hint,DOC_IDS+('id',))
    if expected is not None and str(expected)!=str(doc['source_document_id']):
        doc['issues'].append('manifest ID mismatch')
    body={k:v for k,v in x.items() if k not in DOC_IDS+('id','metadata')+META+PATHS}
    if isinstance(body.get('content'),list) and not any(k in body for k in BLOCKS):
        body['paragraphs']=body.pop('content')
    if any(k in body for k in BLOCKS):
        blocks(doc,body,loc)
    elif isinstance(first(body,TEXT),str) and len(body)==1:
        lines(doc,first(body,TEXT))
    else:
        add(doc,None,render(body),loc)
    return [doc]

def pdf_pages(p):
    try:
        import fitz
        with fitz.open(p) as f:
            return [page.get_text('text',sort=True) for page in f]
    except ImportError:
        try:
            from pypdf import PdfReader
            return [page.extract_text() or '' for page in PdfReader(str(p)).pages]
        except ImportError:
            if not shutil.which('pdftotext'):
                raise ValueError('need PyMuPDF, pypdf or pdftotext')
            raw=subprocess.run(['pdftotext','-layout',str(p),'-'],capture_output=True,timeout=35,check=True)
            return raw.stdout.decode('utf-8').rstrip('\f').split('\f')

def read(p, rel, hint):
    ext=p.suffix.lower()
    if ext=='.json':
        return structured(load(p),rel,hint)
    if ext in ('.jsonl','.ndjson','.csv','.tsv'):
        raw=p.read_text(encoding='utf-8-sig')
        data=([json.loads(t) for t in raw.splitlines() if t.strip()] if ext in ('.jsonl','.ndjson')
              else list(csv.DictReader(io.StringIO(raw),delimiter=',' if ext=='.csv' else '\t')))
        return structured(data,rel,hint)
    d=document(hint,rel,'manifest')
    if ext=='.pdf':
        for n,txt in enumerate(pdf_pages(p),1):
            if not txt.strip():
                d['issues'].append(f'page {n}: no text; inspect image')
            lines(d,txt,n)
    elif ext=='.docx':
        with zipfile.ZipFile(p) as f:
            tree=ET.fromstring(f.read('word/document.xml'))
        for i,para in enumerate(tree.findall('.//{*}p'),1):
            add(d,None,''.join(t.text or '' for t in para.findall('.//{*}t')),f'para{i}')
    elif ext in ('.xml','.html','.htm'):
        if ext=='.xml':
            tree=ET.parse(p).getroot()
            ident=first(tree.attrib,DOC_IDS+('id',))
            if ident is not None:
                d.update(source_document_id=ident,id_origin='source')
            for i,t in enumerate(tree.iter()):
                if t.tag.split('}')[-1] in ('p','paragraph','caption','tr'):
                    add(d,first(t.attrib,PAR_IDS+('id',)),''.join(t.itertext()),f'element{i}')
        else:
            from html.parser import HTMLParser
            class Paragraphs(HTMLParser):
                active=False
                def handle_starttag(self,tag,attrs):
                    if tag in ('p','tr','li','h1','h2','figcaption'):
                        self.active=True
                        self.pid=first(dict(attrs),('data-paragraph-id','id'))
                        self.start=self.getpos()[0]
                        self.buf=[]
                def handle_data(self,txt):
                    if self.active:
                        self.buf.append(txt)
                def handle_endtag(self,tag):
                    if self.active and tag in ('p','tr','li','h1','h2','figcaption'):
                        add(d,self.pid,' '.join(self.buf),f'L{self.start}')
                        self.active=False
            Paragraphs().feed(p.read_text(encoding='utf-8-sig'))
    elif ext in ('.txt','.md'):
        raw=p.read_text(encoding='utf-8-sig')
        chunks=raw.splitlines()
        markers=[i for i,line in enumerate(chunks) if re.match(r'(?i)^[#* ]*(?:source_document_id|document_id|doc_id|paper_id)\s*[:：=]\s*\S',line)]
        if len(markers)>1:
            docs=[]
            for i,a in enumerate(markers):
                b=markers[i+1] if i+1<len(markers) else len(chunks)
                unit=document({},rel,'source')
                lines(unit,'\n'.join(chunks[a:b]),start=a+1)
                if first(hint,DOC_IDS) is not None:
                    unit['issues'].append('manifest maps one ID to a file with multiple document markers')
                docs.append(unit)
            return docs
        lines(d,raw)
    else:
        raise ValueError('unsupported format')
    return [d]

def collect(root,case,order):
    docs,errors,refs,claimed=[],[],{},[]
    skip={'case.json','task.md','comparison-workorder.json','output-contract.md','output-contract.json','README.md'}
    for obj in [order,case]:
        for key in DOCS+('corpus_files','document_paths','materials','input_files','source_document_ids','document_ids','corpus_path','corpus_file'):
            value=obj.get(key,[])
            if isinstance(value,dict) and not any(k in value for k in PATHS+DOC_IDS+BLOCKS+DOCS):
                value=[{'source_document_id':i,**(v if isinstance(v,dict) else {'path':v})} for i,v in value.items()]
            for i,x in enumerate(items(value)):
                if isinstance(x,str):
                    if Path(x).suffix.lower() in FORMATS:
                        x={'path':x}
                    else:
                        if key in ('documents','source_documents','papers','source_document_ids','document_ids'):
                            claimed.append(x)
                        continue
                if not isinstance(x,dict):
                    continue
                path=first(x,PATHS)
                if path:
                    p=(root / str(path)).resolve()
                    if not p.is_relative_to(root):
                        errors.append('outside input: ignored')
                    elif p.is_dir() or p.name in skip:
                        continue
                    else:
                        refs.setdefault(p,x)
                elif any(k in x for k in BLOCKS+TEXT+DOCS):
                    try:
                        docs.extend(structured(x,('workorder' if obj is order else 'case')+f'.{key}[{i}]',{}))
                    except (ValueError,TypeError,KeyError) as e:
                        errors.append(f'inline {key}[{i}]: '+str(e))
                elif first(x,DOC_IDS+('id',)) is not None:
                    claimed.append(first(x,DOC_IDS+('id',)))
    for p in sorted(root.rglob('*')):
        if (p.name not in skip and p.suffix.lower() in FORMATS and p.is_file()
                and not p.is_symlink() and not any(s.startswith('.') for s in p.relative_to(root).parts)
                and p.resolve().is_relative_to(root)):
            refs.setdefault(p.resolve(),{})
    for p,hint in refs.items():
        rel=p.relative_to(root).as_posix()
        try:
            data=read(p,rel,hint)
            if not data:
                raise ValueError('empty collection')
            docs.extend(data)
        except Exception as e:
            d=document(hint,rel,'manifest')
            d['issues'].append(type(e).__name__+': '+str(e).replace(str(root),'input'))
            docs.append(d)
    for ident in dict.fromkeys(claimed):
        if not any(str(d['source_document_id'])==str(ident) for d in docs):
            d=document({'source_document_id':ident},'unsupplied','manifest')
            d['issues'].append('listed document not found')
            docs.append(d)
    for i,d in enumerate(docs,1):
        d['key']=f'd{i}'
        paragraphs=d['paragraphs']
        ids=[str(p['paragraph_id']) for p in paragraphs]
        if not paragraphs:
            d['issues'].append('no readable text')
        if d['id_origin']=='local_path' and '/' in d['path'] and not paragraphs:
            d['issues'].append('verify manifest ID')
        if len(set(ids))!=len(ids):
            d['issues'].append('repeated paragraph IDs; use locator')
        body='\n'.join(p['text'] for p in paragraphs)
        d['text_sha256']=hashlib.sha256(body.encode()).hexdigest()
    return docs,errors
