"""Explicit labels are candidates. Prose decisions require local, checked pointers."""
from collections import Counter, defaultdict
from sources import first, items, name
import re

# role, field meaning, recognized *labels*. Values are never matched by synonym here.
DICTIONARY = {
 'task':('研究任务与目标量 | study task','task|research task|目标任务|任务|研究问题'),
 'study_object':('研究对象、群体及样本范围 | population','study object|population|研究对象|样本'),
 'data_source':('数据源、版本、划分 | dataset & split','data source|dataset|数据源|数据集'),
 'method':('干预或方法、对照 | method & comparator','method|方法|研究方法'),
 'conditions':('其余控制条件 | design conditions','conditions|experimental conditions|实验条件|条件'),
 'metric':('指标定义、方向与时点 | endpoint','metric|metric name|指标|评价指标'),
 'units':('原报告单位与尺度 | scale','units|unit|单位'),
 'material':('材料、配方或基质 | material','material|材料'),
 'pollutant':('污染物、染料或目标物身份 | analyte','pollutant|dye|污染物|染料'),
 'budget':('资源或暴露时长，含单位 | resource limit','budget|预算|资源预算'),
 'observation_unit':('独立观测单位，区分技术重复 | unit of analysis','observation unit|unit of analysis|观测单位|统计单位'),
 'denominator':('统计分母或参照集合 | denominator','denominator|分母|参照总体'),
 'statistic':('点估计类型及汇总方式 | estimand summary','statistic|aggregation|统计量|汇总方式'),
 'result':('对应条件下的原始估计 | estimate','result|estimate|结果|估计值'),
 'conclusion':('方向、强度及不确定性 | finding','conclusion|main finding|结论|主要结论'),
 'limitations':('局限与适用边界 | limits','limitations|limitation|局限|局限性')}
GATES=('task','metric','units','material','pollutant','budget','data_source',
       'conditions','observation_unit','denominator','statistic')
EXTRA=('baseline','split','dataset_version','timepoint','dose','concentration','comparator',
       'follow_up','population','endpoint','evaluation_protocol','test_set')
EMPTY=re.compile(r'^(?:[-–—?]+|n/?a|n\.r\.|nr|not (?:reported|available|specified|applicable|recorded|stated|given|provided|measured|mentioned|disclosed)|unreported|missing|unavailable|unknown|none|null|未报告|未说明|未记录|未提供|未披露|未提及|不详|不适用|无数据|未知)\.?$',re.I)

def label(t):
    return re.sub(r'[\s_-]+',' ',str(t).strip(' *#\t')).casefold()

def specs(x):
    if isinstance(x,dict):
        if any(k in x for k in ('name','field','key','field_id')) and isinstance(name(x),str):
            return [x]
        return [{'name':k,**(v if isinstance(v,dict) else {'definition':v})} for k,v in x.items()]
    return [f if isinstance(f,dict) else {'name':f} for f in items(x)]

def schema(order,policy):
    fields={}
    dims=[]
    for key in ('fields','common_fields','comparison_fields','required_fields','field_dictionary','matrix_fields','comparability_dimensions','dimensions'):
        for f in specs(order.get(key)):
            n=name(f)
            if not isinstance(n,str) or not n:
                continue
            fields.setdefault(n,{}).update(f)
            if key in ('comparability_dimensions','dimensions'):
                dims.append(n)
    for f in specs(policy.get('fields')):
        fields.setdefault(name(f),{}).update(f)
    roles={}
    for k,(desc,words) in DICTIONARY.items():
        matches=[n for n in fields if label(n) in words.split('|')]
        n=policy.get('roles',{}).get(k,k if k in fields or len(matches)!=1 else matches[0])
        roles[k]=n
        f=fields.setdefault(n,{})
        f.setdefault('definition',f.get('description',desc))
        f['aliases']=sorted(set(items(f.get('aliases'))+words.split('|')))
    dims=[roles[k] for k in GATES]+dims+items(policy.get('match'))
    dims+=[k for k in fields if label(k).replace(' ','_') in EXTRA and k not in items(policy.get('vary'))]
    for n in dims+items(policy.get('vary'))+list(policy.get('where',{})):
        fields.setdefault(n,{})
    for n,f in fields.items():
        f.setdefault('definition',f.get('description',n))
    return fields,roles,list(dict.fromkeys(dims))

def reference(doc,p,quote):
    start=p['text'].index(quote)
    context=p['text'][max(0,start-92):start+len(quote)+92]
    return {**({'context':context} if quote!=context else {}),'source_document_id':doc['source_document_id'],'paragraph_id':p['paragraph_id'],
            'locator':p['locator'],'paragraph_id_origin':p['id_origin'],'quote':quote,
            **({'page':p['page']} if 'page' in p else {})}

def candidates(doc,fields):
    labels=defaultdict(set)
    for n,f in fields.items():
        for k in [n,f.get('label',n)]+items(f.get('aliases')):
            labels[label(k)].add(n)
    out=defaultdict(list)
    tables=[]
    entries=[(p,line.strip()) for p in doc['paragraphs'] for line in p['text'].splitlines()]
    def parts(line):
        return [v.strip() for v in line.strip('|').split('|')]
    for i,(hdr,line) in enumerate(entries[:-1]):
        if not line.startswith('|') or not re.fullmatch(r'\|[\s:|-]*--[\s:|-]*\|',entries[i+1][1]):
            continue
        cols=parts(line)
        keys=[next(iter(labels[label(c)])) if len(labels[label(c)])==1 else '' for c in cols]
        vertical=label(cols[0]) in ('field','key','字段','项目') and len(cols)==2
        if not vertical and (len(set(keys)-{''})<2 or len(set(keys)-{''})!=sum(bool(x) for x in keys)):
            continue
        table={}
        for p,row in entries[i+2:]:
            if not row.startswith('|') or len(parts(row))!=len(cols):
                break
            vals=parts(row)
            if vertical:
                names=labels[label(vals[0])]
                if len(names)==1 and vals[1]:
                    out[next(iter(names))].append((vals[1],reference(doc,p,row)))
                continue
            hit={}
            for k,v in zip(keys,vals):
                if k and v:
                    ref=reference(doc,p,row)
                    ref['header']=reference(doc,hdr,line)
                    hit[k]=[(v,ref)]
            if hit:
                table[f't{len(tables)+1}r{len(table)+1}']=hit
        if table:
            tables.append(table)
    for p in doc['paragraphs']:
        for line in p['text'].splitlines():
            t=re.sub(r'^\s*(?:#+\s*|\[[^\]]+\]\s*|(?:paragraph_id|para_id)\s*[:=]\s*\S+\s*|[Pp]\d[\w.-]*[:：]\s*|[-*]\s+)*','',line)
            pair=re.match(r'^([^:：=|]{1,100})\s*[:：=]\s*(.+)$',t)
            if not pair:
                continue
            keys=labels[label(pair[1])]
            if len(keys)!=1:
                continue
            v=pair[2].strip().strip('*').strip()
            if not v:
                continue
            key=next(iter(keys))
            out[key].append((v,reference(doc,p,line.strip())))
    return out,tables

def pointer(doc,ptr):
    if isinstance(ptr,dict):
        pid,part,where=ptr.get('at'),ptr.get('text'),ptr.get('locator')
    else:
        seq=items(ptr)
        if not 1<=len(seq)<=2:
            raise ValueError('use [paragraph_id, literal]')
        pid,part,where=seq[0],seq[1] if len(seq)>1 else None,None
    matches=[p for p in doc['paragraphs'] if (pid is None or str(p['paragraph_id'])==str(pid))
             and (where is None or where==p['locator'])]
    if (pid is None and not where) or len(matches)!=1:
        raise ValueError(f'no unique paragraph {pid!r}')
    p=matches[0]
    if part is None:
        part=p['text']
    if not isinstance(part,str) or not part.strip() or part not in p['text']:
        raise ValueError(f'quote absent at {pid!r}')
    if re.fullmatch(r'[+−-]?\d+(?:\.\d+)?\s*%?',part):
        hits=list(re.finditer(r'(?<![\d.,+−-])'+re.escape(part)+r'(?!\d|[.,]\d)',p['text']))
        if len(hits)!=1:
            raise ValueError('numeric fragment not unique or cuts a larger value')
        left,right=p['text'][:hits[0].start()],p['text'][hits[0].end():]
        if (re.search(r'(?:[~≈≃<>≤≥]\s*|\d\s*%?\s*(?:–|—|~|至|to|-)\s*|at least\s*|at most\s*|约|大于|低于|超过|不超过|(?:±|\+/-)\s*)$',left,re.I)
                or re.match(r'\s*(?:[-–—~至]|to\b)\s*\d',right,re.I)):
            raise ValueError('retain the relation, uncertainty or range with the number')
    return part,reference(doc,p,part)

def bind(doc,spec):
    if isinstance(spec,list) and len(spec)==4:
        spec={'refs':[spec[:2]],'value':spec[2],'why':spec[3]}
    if not isinstance(spec,dict) or 'at' in spec:
        spec={'refs':[spec]}
    state=spec.get('state','reported')
    if state not in ('reported','unreported','uncertain','conflict','not_applicable','unreadable'):
        raise ValueError('unknown cell state')
    pairs=[pointer(doc,x) for x in spec.get('refs',[])]
    why=spec.get('why','')
    if (state!='reported' or 'value' in spec or len(pairs)>1) and not why.strip():
        raise ValueError('explain state / alignment')
    if state in ('reported','conflict','not_applicable') and not pairs:
        raise ValueError('evidence required')
    if state=='conflict' and len(pairs)<2:
        raise ValueError('cite both claims')
    result={'status':state,'evidence':[e for _,e in pairs]}
    if why:
        result['why']=why
    if state=='reported':
        v=spec.get('value',pairs[0][0])
        if not isinstance(v,str) or not v.strip() or EMPTY.fullmatch(v.strip()):
            raise ValueError('need a reported value')
        result['value']=v
        if 'value' in spec:
            result['interpretation']=True
    return result

def automatic(hits,readable):
    if not hits:
        return {'status':'not_located' if readable else 'unreadable','evidence':[]}
    cell={'evidence':[e for v,e in hits]}
    if len(hits)>1:
        cell['status']='ambiguous'
    elif EMPTY.fullmatch(hits[0][0]):
        cell['status']='uncertain'
    else:
        cell.update(status='reported',value=hits[0][0])
    return cell

def build(docs,fields,policy):
    rows,issues,used=[],[],set()
    edits=policy.get('documents',{})
    counts=Counter(str(d['source_document_id']) for d in docs)
    for doc in docs:
        key=doc['key']
        ident=str(doc['source_document_id'])
        alias=ident if counts[ident]==1 and ident in edits else '@'+key
        edit=edits.get(alias,{})
        used.add(alias)
        raw,tables=candidates(doc,fields)
        tab={}
        if tables and not edit.get('ignore_tables'):
            if len(tables)>1:
                issues.append(key+': multiple tables; inspect and use ignore_tables plus arms')
            else:
                tab=tables[0]
        study=edit.get('family') or first(doc['metadata'],('study_id','family_id','doi'))
        if edit.get('family') and not edit.get('family_reason'):
            issues.append(key+': explain family')
        if edit.get('path') and edit['path']!=doc['path']:
            issues.append(key+': changed path')
        if edit.get('sha256') and edit['sha256']!=doc['text_sha256']:
            issues.append(key+': source changed')
        if edit.get('exclude') and not isinstance(edit['exclude'],str):
            issues.append(key+': explain exclusion')
        picked={}
        for pid,selections in edit.get('pick',{}).items():
            for n,part in selections.items():
                if n in picked or n in edit.get('cells',{}):
                    issues.append(key+': duplicate selection '+n)
                picked[n]=[pid,part]
        arms=edit.get('arms') or {a:{} for a in tab} or {'all':{}}
        for a,overrides in arms.items():
            rid=key+'/'+a
            values={**picked,**edit.get('cells',{}),**overrides}
            for extra in values.keys()-fields.keys():
                issues.append(rid+': undeclared field '+extra)
            cells={}
            for n in fields:
                try:
                    c=bind(doc,values[n]) if n in values else automatic(raw[n]+tab.get(a,{}).get(n,[]),bool(doc['paragraphs']))
                    if n==policy.get('roles',{}).get('result','result') and c.get('value','').endswith('%'):
                        value=re.escape(c['value'])
                        if any(re.search(value+r'\s*(?:CI\b|confidence|interval|credible|置信|可信)',e.get('context',e['quote']),re.I) for e in c['evidence']):
                            raise ValueError('confidence level cannot serve as the estimate')
                    cells[n]=c
                except (ValueError,TypeError,KeyError) as e:
                    issues.append(f'{rid}.{n}: {e}')
                    cells[n]={'status':'invalid','evidence':[]}
            row={'row_id':rid,'source_document_id':doc['source_document_id'],'document_key':key,
                 'arm':a,'cells':cells,'reviewed':edit.get('reviewed') is True}
            for k,v in [('family',study),('family_reason',edit.get('family_reason')),('exclusion',edit.get('exclude'))]:
                if v:
                    row[k]=v
            if policy.get('where'):
                row['scope_check']={n:('unknown' if cells[n]['status']!='reported' else
                    'inside' if cells[n]['value'] in items(target) else 'outside') for n,target in policy['where'].items()}
            rows.append(row)
    issues+=['unused or ambiguous document key: '+k for k in sorted(edits.keys()-used)]
    return rows,issues
