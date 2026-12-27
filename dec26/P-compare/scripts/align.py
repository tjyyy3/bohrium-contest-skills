"""Separate identity, design, and interpretation. No transitive alignment or pooling."""
from itertools import combinations
from decimal import Decimal
from collections import defaultdict
from sources import items, GROUPS, LINKS
import re

def clean(s):
    return ' '.join(s.split())

def keys(d,r):
    m=d['metadata']
    ids={('id',str(d['source_document_id']))}
    if d['paragraphs']:
        ids.add(('content',d['text_sha256']))
    if m.get('doi'):
        ids.add(('doi',re.sub(r'^(?:https?://(?:dx\.)?doi.org/|doi:\s*)','',str(m['doi']).strip().lower())))
    for link in LINKS:
        for v in items(m.get(link)):
            if isinstance(v,(str,int)):
                ids.add(('id',str(v)))
    for v in [m.get(k) for k in GROUPS]+[r.get('family')]:
        if v is not None:
            ids.add(('family',str(v)))
    return ids

def check_versions(docs,rows):
    seen=defaultdict(set)
    active={r['document_key'] for r in rows if not r.get('exclusion')}
    for r in rows:
        for k in keys(docs[r['document_key']],r):
            seen[k].add(r['document_key'])
    # A correction can itself be superseded. Resolve related versions as a whole.
    clusters=[]
    for (why,_),ks in sorted(seen.items()):
        if len(ks)<2:
            continue
        ks=set(ks)
        reasons={why}
        for existing,causes in list(clusters):
            if existing & ks:
                ks.update(existing)
                reasons.update(causes)
                clusters.remove((existing,causes))
        clusters.append((ks,reasons))
    groups=[]
    hold=set()
    for ks,reasons in clusters:
        unresolved=len(ks & active)>1
        if unresolved:
            hold.update(ks & active)
        groups.append({'link':'+'.join(sorted(reasons)),'documents':sorted(ks),'retained':sorted(ks & active),'unresolved':unresolved})
    return groups,hold

def contrast(a,b,roles):
    av,bv=[r['cells'][roles['result']] for r in (a,b)]
    if any(v['status']!='reported' or v.get('interpretation') for v in (av,bv)):
        return
    u=a['cells'][roles['units']].get('value')
    if not u or u != b['cells'][roles['units']].get('value'):
        return
    numbers=[]
    for v in (av,bv):
        value=v['value']
        if not any(value in e['quote'] for e in v['evidence']):
            return
        m=re.fullmatch(r'([-+−]?\d{1,12}(?:\.\d{1,12})?)\s*(%?)',value)
        if not m or (m[2] and u!='%'):
            return
        numbers.append(Decimal(m[1].replace('−','-')))
    return {'minuend':av['value'],'subtrahend':bv['value'],'left_minus_right':str(numbers[0]-numbers[1]),
            'unit':'percentage points' if u=='%' else u,'interpretation':'descriptive point difference only'}

def compare(docs,rows,roles,gates,policy,issues):
    directory={d['key']:d for d in docs}
    versions,hold=check_versions(directory,rows)
    varies=items(policy.get('vary'))
    if set(varies)&set(gates):
        issues.append('fixed and varying fields overlap')
    if len(set(roles.values()))!=len(roles):
        issues.append('different roles cannot share one field')
    pairs=[]
    for a,b in combinations(rows,2):
        pair={'left':a['row_id'],'right':b['row_id'],
              'left_source_document_id':a['source_document_id'],'right_source_document_id':b['source_document_id']}
        tests={}
        for n in gates:
            x,y=a['cells'][n],b['cells'][n]
            if x['status']==y['status']=='not_applicable' and n not in [roles[k] for k in ('task','metric','units','observation_unit','denominator','statistic')]:
                tests[n]='both_not_applicable'
            elif x['status']!='reported' or y['status']!='reported':
                tests[n]='unknown'
            elif n==roles['units'] and (x.get('interpretation') or y.get('interpretation')):
                tests[n]='unknown'
            elif n==roles['budget'] and any(re.fullmatch(r'[0-9.,]+',c['value']) for c in (x,y)):
                tests[n]='unknown'
            elif clean(x['value'])!=clean(y['value']):
                tests[n]='different'
            else:
                tests[n]='matched'
        pair['tests']=tests
        diff=[n for n,state in tests.items() if state=='different']
        missing=[n for n,state in tests.items() if state=='unknown']
        pair['different'],pair['unresolved']=diff,missing
        pair['varying']={n:[r['cells'][n].get('value',r['cells'][n]['status']) for r in (a,b)] for n in varies}
        blockers=[]
        outside=sorted({n for r in (a,b) for n,status in r.get('scope_check',{}).items() if status!='inside'})
        if outside:
            pair['scope_exceptions']=outside
            blockers.append('outside_or_unconfirmed_scope')
        da,db=[directory[r['document_key']] for r in (a,b)]
        if any(r.get('exclusion') for r in (a,b)):
            blockers.append('excluded_source')
        if keys(da,a)&keys(db,b) or any({da['key'],db['key']}<=set(v['documents']) for v in versions):
            blockers.append('same_source_or_family')
        if {da['key'],db['key']} & hold:
            blockers.append('unresolved_version')
        if da['issues'] or db['issues']:
            blockers.append('source_issue')
        if any(r['cells'][n]['status']!='reported' for n in varies for r in (a,b)):
            blockers.append('unknown_comparison_factor')
        if not all(r['reviewed'] for r in (a,b)) or not policy.get('scope') or not varies:
            blockers.append('review_required')
        if issues:
            blockers.append('invalid_review_or_input')
        if diff or any(v=='outside' for r in (a,b) for v in r.get('scope_check',{}).values()):
            status='noncomparable'
        elif missing or blockers:
            status='insufficient_information'
        else:
            status='comparable'
        if 'same_source_or_family' in blockers or 'excluded_source' in blockers:
            status='excluded'
        pair.update(status=status,blockers=blockers)
        if status=='comparable' and policy.get('difference') is True:
            d=contrast(a,b,roles)
            if d:
                pair['difference']=d
            else:
                pair['calculation_blocked']='require two unambiguous original point estimates on one scale'
        pairs.append(pair)
    return versions,pairs

def findings(rows,policy,issues):
    by_id={r['row_id']:r for r in rows}
    result=[]
    for i,f in enumerate(policy.get('findings',[])):
        cited=[]
        try:
            if not f['text'].strip() or not f['limits'].strip() or not f['relation'].strip():
                raise ValueError('need interpretation and limits')
            for rid,names in f['basis'].items():
                r=by_id[rid]
                if not names:
                    raise ValueError('empty basis')
                for n in items(names):
                    cell=r['cells'][n]
                    if not cell['evidence'] or cell['status'] in ('ambiguous','invalid'):
                        raise ValueError('no resolved citation: '+rid+'.'+n)
                    cited.append({'row_id':rid,'field':n,'source_document_id':r['source_document_id'],
                                   'paragraph_ids':[e['paragraph_id'] for e in cell['evidence']]})
            if len({by_id[x['row_id']]['document_key'] for x in cited})<2:
                raise ValueError('need two papers for cross-source finding')
            result.append({**f,'citations':cited})
        except (KeyError,ValueError,TypeError) as e:
            issues.append(f'finding {i+1}: {e}')
    return result
