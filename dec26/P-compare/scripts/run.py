"""Read, align, and audit one comparison workorder. No network or background services."""
import argparse
import hashlib
import re
import json
import sys
from pathlib import Path
from collections import Counter
from sources import collect, first, items, load
from matrix import schema, build
from align import compare, findings

def save(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(text,encoding='utf-8',newline='\n')

def dump(x):
    return json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False)+'\n'

from contract import required, check_contract

def read_inputs(root):
    errors=[]
    def get(path):
        try:
            obj=load(root/path)
            if not isinstance(obj,dict):
                raise ValueError('expected object')
            return obj
        except (OSError,ValueError) as e:
            errors.append(f'{path}: {type(e).__name__}')
            return {}
    case=get('case.json')
    order=get('comparison-workorder.json')
    if not order:
        order=first(case,('comparison_workorder','workorder'),{})
    if not isinstance(order,dict):
        order={}
    try:
        task=(root/'task.md').read_text(encoding='utf-8-sig')
        if not task.strip():
            errors.append('empty task.md')
    except (OSError,ValueError):
        task=''
        errors.append('missing/unreadable task.md')
    if 'case_id' not in case or case['case_id'] in ('',None):
        errors.append('case_id missing')
    case={**case,'_task_text':task}
    docs,more=collect(root,case,order)
    return case,order,task,docs,errors+more

def index(docs,fields,order,task):
    lines=['# Input inventory','',task,'','## Comparison workorder',dump(order),'## Fields',', '.join(fields)]
    for d in docs:
        lines+=['',f"## {d['key']} | {d['source_document_id']} | {d['path']}",str(d['metadata']),*d['issues']]
        for p in d['paragraphs']:
            lines.append(f"{p['paragraph_id']}\t{p['locator']}\t{p['text']}")
    return '\n'.join(lines)+'\n'

def input_id(case,order,docs):
    data=[case,order,[(d['source_document_id'],d['path'],d['metadata'],d['text_sha256'],
                       [(p['paragraph_id'],p['locator']) for p in d['paragraphs']]) for d in docs]]
    return hashlib.sha256(dump(data).encode('utf-8')).hexdigest()

def starter(result):
    docs=result['sources']
    counts=Counter(str(d['source_document_id']) for d in docs)
    choices={}
    for d in docs:
        k=str(d['source_document_id'])
        choices[k if counts[k]==1 else '@'+d['key']]={'reviewed':False,'cells':{}}
    return {'input_id':result['input_id'],'scope':'','vary':[],'where':{},
            'difference':False,'documents':choices,'findings':[]}

def queue(docs,result):
    lines=['# 复核队列 · 所列文本仅供定位，须查上下文。完整段落在 index.md。',
           '必核字段  '+', '.join(result['alignment_fields']),'',*result['errors']]
    terms=re.compile(r'\d\s*(?:%|±|mg|ml|min|h\b|epochs?|K\b)|\bn\s*=|p\s*[<=>]|'
                     r'baseline|sample|confidence|limit|compar|train|test|yield|efficien|were|'
                     r'局限|对照|结果|条件|分母|独立|重复|相比|每组|平均|未[测报]|排除|表\s*\d',re.I)
    for d in docs:
        lines+=['',f"## {d['key']} · {d['source_document_id']} · {d['path']}",*d['issues']]
        for row in result['comparison_matrix']:
            if row['document_key']!=d['key']:
                continue
            auto=[]; todo=[]
            for n,c in row['cells'].items():
                if c['status']=='reported':
                    auto.append(n+'='+c['value'].replace('\n',' ')[:55]+' @'+str(c['evidence'][0]['paragraph_id']))
                else:
                    todo.append(n+'('+c['status']+')')
            lines += [row['row_id']+'  '+' / '.join(auto),'需核  '+', '.join(todo)]
        ranked=[]
        for i,p in enumerate(d['paragraphs']):
            text=p['text']
            hits=list(terms.finditer(text))
            if hits:
                a=max(0,hits[0].start()-80)
                ranked.append((-min(len(hits),8),i,str(p['paragraph_id'])+'\t'+text[a:a+215].replace('\n',' ')))
        lines.extend(v[2] for v in sorted(ranked)[:8])
    return '\n'.join(lines)+'\n'

def build_result(case,order,docs,policy,errors):
    identity=input_id(case,order,docs)
    if policy.get('input_id',identity)!=identity:
        policy={}
        errors=errors+['input changed: re-check IDs and citations before updating input_id']
    fields,roles,gates=schema(order,policy)
    rows,issues=build(docs,fields,policy)
    issues=errors+issues
    claims=findings(rows,policy,issues)
    versions,pairs=compare(docs,rows,roles,gates,policy,issues)
    eligible={frozenset((p['left'],p['right'])) for p in pairs if p['status']=='comparable'}
    estimated={r['row_id'] for r in rows if r['cells'][roles['result']]['status']=='reported'}
    retained=[]
    for claim in claims:
        ids=list(claim['basis'])
        if claim['relation'] in ('conditional_order','quantitative') and (not set(ids)<=estimated or any(
            frozenset((x,y)) not in eligible for i,x in enumerate(ids) for y in ids[i+1:])):
            issues.append('quantitative claim outside eligible pairs; revise finding')
        elif not any(e.startswith('input changed:') for e in issues):
            retained.append(claim)
    claims=retained
    pending,missing,blocked,conflicts,evidence=[],[],[],[],[]
    for row in rows:
        rid=row['row_id']
        if not row['reviewed']:
            pending.append(rid+' needs source and scope review')
        for n,c in row['cells'].items():
            status=c['status']
            if status!='reported':
                ref={'row_id':rid,'field':n,'status':status}
                if 'why' in c:
                    ref['reason']=c['why']
                if status=='unreported':
                    missing.append(ref)
                elif status!='not_applicable':
                    blocked.append(ref)
                if status=='conflict':
                    conflicts.append(ref)
            for e in c['evidence']:
                evidence.append({'row_id':rid,'field':n,**e})
    for d in docs:
        pending.extend(d['key']+' '+x for x in d['issues'])
    if any(v['unresolved'] for v in versions):
        pending.append('select or exclude related versions')
    if not policy.get('scope') or not policy.get('vary'):
        pending.append('define scope and comparison factor')
    if not claims:
        pending.append('review cross-document conclusion and limits')
    if len({r['document_key'] for r in rows if not r.get('exclusion')})<2:
        pending.append('fewer than two retained documents')
    if any(not next(r for r in rows if r['row_id']==c['row_id']).get('exclusion') for c in blocked):
        pending.append('inspect unresolved cells')
    contract=case.get('output_contract',{})
    keys=list(dict.fromkeys(required(contract)+required(order.get('output_contract',{}))))
    sources=[{**{k:v for k,v in d.items() if k!='paragraphs'},'paragraph_count':len(d['paragraphs']),
              'local_paragraph_ids':[p['paragraph_id'] for p in d['paragraphs'] if p['id_origin']=='local']} for d in docs]
    synthesis={'pooled':False,'where':policy.get('where',{}),'scope':policy.get('scope','Scope unreviewed.'),
               'vary':items(policy.get('vary')),'findings':claims,
               'comparable_pairs':[[p['left'],p['right']] for p in pairs if p['status']=='comparable'],
               'quantitative_pairs':sum('difference' in p for p in pairs),
               'limits':policy.get('limits','No inference beyond the supplied conditions. No pooled effect.')}
    changes=['Indexed original materials; retained unlocated cells.']
    if policy:
        changes.append('Rebuilt with cited review decisions; rechecked document links and all row pairs.')
    result={'status':'partial','input_id':identity,'question':first(order,('question','task','objective'),case.get('question','See task.md')),
        'field_definitions':fields,'role_map':roles,'alignment_fields':gates,
        'sources':sources,'versions':versions,'comparison_matrix':rows,'comparability_pairs':pairs,
        'noncomparable_conditions':[{k:p[k] for k in ('left','right','different','unresolved','blockers','scope_exceptions') if k in p} for p in pairs if p['status']!='comparable'],
        'unreported_conditions':missing,'evidence':evidence,'conflicts':conflicts+[c for c in claims if c['relation']=='conflict'],
        'synthesis':synthesis,'uncertainty':{'unresolved_cells':blocked,'needs_review':pending,'limits':synthesis['limits']},
        'changes':changes+items(policy.get('changes')),'errors':issues,
        'contract_fields':keys,'files':['result.json','comparison.md']}
    if 'case_id' in case:
        result['case_id']=case['case_id']
    for dest,src in policy.get('export',{}).items():
        if src not in result or dest in result:
            issues.append('invalid export: '+dest)
        else:
            result[dest]=result[src]
    gaps=[k for k in keys if k not in result]
    if gaps:
        issues.append('adapt original contract fields: '+', '.join(gaps))
    if not docs or not any(d['paragraphs'] for d in docs):
        result['status']='unable_to_determine'
        pending.append('supply readable documents')
    elif not issues and not pending:
        result['status']='success'
    if 'case_id' not in case:
        result['status']='input_error'
    return result

def escape(s):
    return str(s).replace('&','&amp;').replace('<','&lt;').replace('|',r'\|').replace('\n',' ↵ ')

def report(r):
    rows=r['comparison_matrix']
    s=r['synthesis']
    lines=[f"# {escape(r.get('case_id','Missing case ID'))} · {r['status']}",'',escape(r['question']),'',
           '**范围** '+escape(s['scope']),'','**限制** '+escape(s['limits']),'',
           '各行仅作条件内对照，不跨研究合并。左减右为描述性差值。']
    if s['where']:
        lines+=['','限定值  '+escape(' · '.join(k+' = '+', '.join(map(str,items(v))) for k,v in s['where'].items()))]
    for f in s['findings']:
        citations=' · '.join(c['row_id']+'.'+c['field']+' ['+str(c['source_document_id'])+' / '+','.join(map(str,c['paragraph_ids']))+']' for c in f['citations'])
        lines+=['',f"**{escape(f['relation'])}** {escape(f['text'])}",'',
                '边界  '+escape(f['limits']),'','查证  '+escape(citations)]
    lines+=['','## 来源与版本','']
    for d in r['sources']:
        meta=' · '.join(k+'='+str(v) for k,v in d['metadata'].items())
        source_label=' · 本地标识' if d['id_origin']=='local_path' else ''
        lines.append(f"- {d['key']} · {escape(d['source_document_id'])}{source_label} · {escape(d['path'])} · {escape(meta)} · {d['paragraph_count']} 段")
        if d['local_paragraph_ids']:
            lines.append(f"  - {len(d['local_paragraph_ids'])} 个本地定位符，以 @ 开头。")
    for row in rows:
        if row.get('exclusion'):
            lines.append('- '+escape(row['row_id'])+' 保留但排除于定量比较，'+escape(row['exclusion']))
    for group in r['versions']:
        active=', '.join(group['retained']) or '无'
        lines.append('- 同源线索 '+escape(group['link'])+' · '+escape(', '.join(group['documents']))+
                     ' · 保留 '+escape(active)+(' · 版本待定' if group['unresolved'] else ''))
    anchor={(rid,n,j):f'ev{i}' for i,(rid,n,j) in enumerate(
        ((row['row_id'],n,j) for row in rows for n,c in row['cells'].items() for j in range(len(c['evidence']))),1)}
    def grid(header):
        lines.extend(['','| '+' | '.join(map(escape,header))+' |','|'+' --- |'*len(header)])
    for start in range(0,len(rows),4):
        batch=rows[start:start+4]
        lines+=['','## 逐格比较 · '+str(1+start//4),'','单元格末尾为该列文献的段落 ID。† 表示有解释性归一，详见证据。']
        grid(['字段']+[x['row_id']+' · '+str(x['source_document_id']) for x in batch])
        for n in r['field_definitions']:
            vals=[n]
            for x in batch:
                c=x['cells'][n]
                ids=', '.join('['+str(e['paragraph_id']).replace(']',r'\]')+'](#'+anchor[x['row_id'],n,j]+')' for j,e in enumerate(c['evidence']))
                vals.append(c.get('value',c['status'])+('†' if c.get('interpretation') else '')+(' '+ids if ids else ''))
            lines.append('| '+' | '.join(map(escape,vals))+' |')
    lines+=['','## 两两核对','', '固定字段  '+escape(', '.join(r['alignment_fields'])),'','对比变量  '+escape(', '.join(s['vary']))]
    grid(['左 / 右','判定','不同','未决','其他阻断项','左 − 右'])
    for p in r['comparability_pairs']:
        d=p.get('difference')
        v=[p['left']+' / '+p['right'],p['status'],', '.join(p['different']),', '.join(p['unresolved']),
           ', '.join(p['blockers']+p.get('scope_exceptions',[])),d['left_minus_right']+' '+d['unit'] if d else ('估计不可直接相减' if p.get('calculation_blocked') else '未计算')]
        lines.append('| '+' | '.join(map(escape,v))+' |')
    lines+=['','## 待核与异常','']
    for x in r['errors']+r['uncertainty']['needs_review']:
        lines.append('- '+escape(x))
    if not (r['errors'] or r['uncertainty']['needs_review']):
        lines.append('无待处理错误。未报告与排除项见逐格记录。')
    lines+=['','## 原文证据']
    for row in rows:
        lines+=['',f"### {escape(row['row_id'])} · {escape(row['source_document_id'])}",'']
        for n,c in row['cells'].items():
            why=c.get('why','')
            for j,e in enumerate(c['evidence']):
                aid=anchor[row['row_id'],n,j]
                txt=e.get('context',e['quote'])
                if 'header' in e:
                    txt=e['header']['quote']+' ↵ '+txt
                lines.append(f"- <a id='{aid}'></a>**{escape(n)}** [{escape(e['paragraph_id'])} · {escape(e['locator'])}] {escape(txt)}")
            if why or not c['evidence']:
                lines.append(f"- {escape(n)} · {escape(c['status'])} {escape(why)}")
    return '\n'.join(lines)+'\n'

def verify(actual,reference,case,docs):
    errors=[]
    if actual.get('case_id')!=case.get('case_id') or 'case_id' not in actual:
        errors.append('case_id mismatch or absent')
    errors.extend(check_contract(case.get('output_contract',{}),actual)[0])
    errors.extend('missing field: '+k for k in reference['contract_fields'] if k not in actual)
    for k,expected in reference.items():
        if k not in actual or actual[k]!=expected:
            errors.append('rebuild mismatch: '+k)
    by_key={d['key']:{(str(p['paragraph_id']),p['locator']):p['text'] for p in d['paragraphs']} for d in docs}
    for row in actual.get('comparison_matrix',[]):
        for n,c in row['cells'].items():
            if c['status']=='reported' and not c['evidence']:
                errors.append(row['row_id']+'.'+n+' has no evidence')
            for e in c['evidence']:
                for ref in [e]+([e['header']] if 'header' in e else []):
                    key=(str(ref['paragraph_id']),ref['locator'])
                    if ref['source_document_id']!=row['source_document_id'] or not ref['quote'] or ref['quote'] not in by_key[row['document_key']].get(key,''):
                        errors.append(row['row_id']+'.'+n+' invalid quote')
    return errors

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input',required=True,type=Path)
    ap.add_argument('--work',required=True,type=Path)
    ap.add_argument('--out',required=True,type=Path)
    ap.add_argument('--review',type=Path)
    ap.add_argument('--check',action='store_true',help='verify existing result, without rewriting it')
    args=ap.parse_args()
    root=args.input.resolve()
    if not root.is_dir() or any(p.resolve().is_relative_to(root) for p in [args.work,args.out]):
        ap.error('use a readable input directory and separate work and output directories outside it')
    case,order,task,docs,errors=read_inputs(root)
    policy={}
    if args.review:
        try:
            policy=load(args.review)
            if not isinstance(policy,dict):
                raise ValueError('expected review object')
            for k in ('documents','where','roles','export'):
                if not isinstance(policy.get(k,{}),dict):
                    raise ValueError(k+' must be an object')
            for k in ('match','vary','findings'):
                if not isinstance(policy.get(k,[]),list):
                    raise ValueError(k+' must be a list')
            for ident,edit in policy.get('documents',{}).items():
                if not isinstance(edit,dict) or not all(isinstance(edit.get(k,{}),dict) for k in ('cells','arms','pick')):
                    raise ValueError('invalid document edit: '+ident)
        except (ValueError,OSError) as e:
            errors.append('review: '+str(e))
            policy={}
    try:
        result=build_result(case,order,docs,policy,errors)
    except (ValueError,KeyError,AttributeError,TypeError) as e:
        result=build_result(case,{},docs,{},errors+['invalid workorder or review: '+str(e)])
    dest=args.out/'result.json'
    if not args.check:
        save(args.work/'index.md',index(docs,result['field_definitions'],order,task))
        save(args.work/'inspect.md',queue(docs,result))
        if not args.review:
            save(args.work/'review-start.json',dump(starter(result)))
        save(dest,dump(result))
        save(args.out/'comparison.md',report(result))
    try:
        actual=load(dest)
        checks=verify(actual,result,case,docs)
        checks+=check_contract(order.get('output_contract',{}),actual)[0]
        if (args.out/'comparison.md').read_text(encoding='utf-8')!=report(result):
            checks.append('comparison.md differs from rebuilt report')
    except (KeyError,ValueError,OSError,TypeError,AttributeError) as e:
        checks=['verification failed: '+str(e)]
    summary_status='verification_failed' if args.check and checks else result['status']
    print(json.dumps({'case_id':result.get('case_id'),'status':summary_status,'documents':len(docs),
        'rows':[r['row_id']+'='+str(r['source_document_id']) for r in result['comparison_matrix']],
        'pairs':dict(Counter(p['status'] for p in result['comparability_pairs'])),
        'differences':result['synthesis']['quantitative_pairs'],'references':len(result['evidence']),
        'needs_review':result['uncertainty']['needs_review'][:12],'errors':result['errors'][:12],'audit':checks[:10]},ensure_ascii=False))
    return 2 if checks or result['errors'] else (0 if result['status']=='success' else 1)

if __name__=='__main__':
    sys.exit(main())
