"""Assemble an editor's explicit decisions into a versioned, traceable library."""
from copy import deepcopy
import re

from materials import ROLES, STATES, compact, indexed, require, texts


def inspect_prior(case):
    issues = []
    def fault(key, why):
        issues.append({'object':key,'reason':why})
    if not case.prior:
        return issues
    for key, rows in case.prior.items():
        if key in ('existing_library','existing_pending'):
            flag = 'pending' if key=='existing_pending' else 'collected'
            for t in rows['terms']:
                if t.get('status') != flag:
                    fault(t['term_id'],'旧记录状态与所在表冲突')
    if 'existing_sources' in case.prior:
        original = indexed(case.prior['existing_sources'].get('sources'), 'source_id','旧来源')
        for sid, old in original.items():
            if sid not in case.src:
                fault(sid,'旧入口在当前包中无对应卡')
                continue
            master = case.src[sid]
            for k in ('url','work_id','citation'):
                if old.get(k)!=master.get(k):
                    fault(sid,'旧来源字段与本版不一致 '+k)
            for q in old.get('excerpts',[]):
                if q not in master['excerpts']:
                    fault(sid,'旧来源摘录有出入 '+q.get('excerpt_id',''))
    for tid,t in case.old.items():
        links=t.get('evidence_ids',[])
        if t.get('status')=='collected' and not links:
            fault(tid,'旧表收录项无证据')
        for link in links:
            if case.old_ev.get(link,{}).get('term_id') != tid:
                fault(tid,'反向关联有误 '+link)
    for eid,e in case.old_ev.items():
        if eid not in case.old.get(e.get('term_id'),{}).get('evidence_ids',[]):
            fault(eid,'证据未被相应原条目引用')
        origin=case.q.get(e.get('excerpt_id'))
        if not origin or origin[0]!=e.get('source_id'):
            fault(eid,'无原文或入口不符')
        elif any(origin[1][k]!=e.get(k) for k in ('quote','locator','language')):
            fault(eid,'引文、位置或语种与原卡不同')
    return issues


def add_links(case, links, tid, groups):
    for group in groups:
        require(isinstance(group,list) and len(group)==3,'支持组应为 [类型,摘录号数组,说明]')
        role, refs, note=group
        require(role in ROLES and isinstance(refs,list) and refs and len(refs)==len(set(refs))
                and isinstance(note,str) and note.strip(), '支持组不完整 '+tid)
        require(all(r in case.q for r in refs),'摘录不存在 '+str(refs))
        if role=='bilingual_mapping':
            require({case.q[k][1]['language'] for k in refs}=={'zh','en'},'对应组须有两种原文 '+tid)
        for x in refs:
            source,q=case.q[x]
            key=tid+'@'+x
            require(key not in links,'同一条目重复绑定摘录，请合并理由或先移除旧链接 '+key)
            links[key]={'evidence_id':key,'term_id':tid,'source_id':source,
                       'work_id':case.src[source]['work_id'],**q,
                       'support_type':role,'concept_note':note,
                       'related_excerpt_ids':[v for v in refs if v!=x]}


def validate(case, records, ev):
    """Check both directions, form anchors, group membership and verbatim equality."""
    for eid,e in ev.items():
        tid,x=e['term_id'],e['excerpt_id']
        require(tid in records and eid in records[tid]['evidence_ids'], '悬空证据 '+eid)
        require(x in case.q,'未知引文 '+x)
        sid,q=case.q[x]
        require(e['source_id']==sid and all(q.get(k)==e.get(k) for k in ('excerpt_id','quote','locator','language'))
                and e['work_id']==case.src[sid]['work_id'],'引文、位置、语种或来源不符 '+eid)
        require(e.get('support_type') in ROLES and e.get('concept_note'),'缺少支持类别或说明 '+eid)
        group=[x]+e.get('related_excerpt_ids',[])
        require(len(group)==len(set(group)), '重复摘录关联 '+eid)
        if e['support_type']=='bilingual_mapping':
            require({case.q[j][1]['language'] for j in group}=={'zh','en'},'残缺双语对应 '+eid)
        for ref in group[1:]:
            other=ev.get(tid+'@'+ref,{})
            require(other.get('support_type')==e['support_type'] and other.get('concept_note')==e['concept_note']
                    and set(group)=={ref,*other.get('related_excerpt_ids',[])}, '支持组不对称 '+eid)
    used={}
    for tid,t in records.items():
        texts(t, 'term_id zh en subfield definition usage_boundary status status_reason', tid)
        require(t['status'] in ('pending','collected') and tid==t['term_id'],'无效状态或编号 '+tid)
        require(t['subfield']==case.cfg['subfield'], '范围不一致 '+tid)
        require(isinstance(t.get('aliases'),list) and isinstance(t.get('evidence_ids'),list),'缺列表 '+tid)
        ids=t['evidence_ids']
        require(len(set(ids))==len(ids) and all(x in ev and ev[x]['term_id']==tid for x in ids),
                '反向证据引用不完整 '+tid)
        refs={ev[key]['excerpt_id'] for key in ids}
        if t['status']=='pending':
            texts(t,'need',tid)
            continue
        require(any(ev[key]['support_type']=='bilingual_mapping' for key in ids),'无双语比对 '+tid)
        texts(t,'rendering',tid)
        for lang in ('zh','en'):
            anchor=t.get('heads',{}).get(lang)
            require(anchor in refs and case.q[anchor][1]['language']==lang,'主词形未锚定 '+tid+' '+lang)
            attested=t.get('attested',{}).get(lang,t[lang])
            require(compact(attested) and compact(attested) in compact(case.q[anchor][1]['quote']),
                    '词形需原文或显式规范化依据 '+tid+' '+lang)
        key=(compact(t['zh']),compact(t['en']))
        require(key not in used,'词头组合重复 '+tid+' / '+used.get(key,''))
        used[key]=tid
        for a in t['aliases']:
            texts(a,'form language via limit',tid+' 变体')
            ref=a['via']
            require(ref in refs and a['language']==case.q[ref][1]['language'],'变体缺同语种证据 '+tid)
            require(compact(a.get('attested',a['form'])) in compact(case.q[ref][1]['quote']),
                    '变体未见于引文 '+tid+' '+a['form'])


def diff(left,right):
    fields=sorted(k for k in set(left)|set(right) if left.get(k)!=right.get(k))
    return ({k:left[k] for k in fields if k in left},{k:right[k] for k in fields if k in right})


def assemble(case, plan, partial=False):
    require(plan.get('case_id')==case.cid and plan.get('basis')==case.stamp,'案号或输入指纹不匹配')
    require(partial or not case.issues,'引用材料不齐，须先恢复输入或交部分报告')
    texts(plan,'version',case.cid)
    prior_version=case.prior.get('existing_library',{}).get('library_version')
    version=plan['version']
    require(version!=prior_version,'必须另存版本')
    records,ev=deepcopy(case.old),deepcopy(case.old_ev)
    changes=[]
    for tid,edit in indexed(plan.get('edits',[]),'term_id','编辑').items():
        texts(edit,'reason',tid)
        old=deepcopy(records.get(tid,{}))
        before_links={k:v for k,v in ev.items() if v['term_id']==tid}
        if edit.get('merge_into'):
            target=edit['merge_into']
            require(old and target!=tid and target in records, '待合并 ID 或去向不存在')
            del records[tid]
            for key in before_links:
                del ev[key]
            changes.append(dict(kind='merge',from_id=tid,to_id=target,before=old,
                                after={'term_id':target},reason=edit['reason'],
                                evidence_ids=records[target]['evidence_ids']))
            continue
        require(isinstance(edit.get('set',{}),dict),'修订须使用字段对象')
        patch=edit.get('set',{})
        require(not set(patch).intersection({'term_id','subfield','evidence_ids'}),'不可直接改 ID、子方向或证据列表')
        current=deepcopy(old) if old else dict(term_id=tid,subfield=case.cfg['subfield'],aliases=[])
        current.update(patch)
        for x in edit.get('remove',[]):
            key=tid+'@'+x
            require(key in ev,'无法移除不存在的旧证据 '+key)
            del ev[key]
        add_links(case,ev,tid,edit.get('support',[]))
        current['evidence_ids']=[k for k,v in ev.items() if v['term_id']==tid]
        records[tid]=current
        if case.mode=='build':
            continue
        before,after=diff(old,current)
        altered=[k for k,v in before_links.items() if k in ev and v!=ev[k]]
        if altered:
            before['support_notes']={k:before_links[k]['concept_note'] for k in altered}
            after['support_notes']={k:ev[k]['concept_note'] for k in altered}
        require(before or after,'无变化请写评阅或回执 '+tid)
        kind='add' if not old else ('revise' if old.get('status')==current['status'] else 'reclassify')
        changes.append(dict(kind=kind,term_id=tid,before=before,after=after,
                            reason=edit['reason'],evidence_ids=current['evidence_ids']))
    validate(case,records,ev)
    for i in changes:
        if i['kind']=='merge':
            require(i['to_id'] in records,'合并去向不再有效')
            i['evidence_ids']=records[i['to_id']]['evidence_ids']
    requests={r['request_id']:r for r in (case.docs.get('change_requests') or {}).get('requests',[])}
    tickets=indexed(plan.get('tickets',[]),'id','回执')
    require(partial or set(tickets)==set(case.questions()),'问题回执未逐项覆盖')
    for rid,r in tickets.items():
        texts(r,'outcome note',rid)
        tids=r.get('term_ids',[])
        require(all(k in records for k in tids),'回执指向未知 ID '+rid)
        require(all(e in case.q for e in r.get('refs',[])), '回执引文不存在 '+rid)
        if r.get('issue'):
            require(r['issue'] in STATES,'未知问题状态')
        if rid in requests and 'incoming_ref' in requests[rid]:
            origin=requests[rid]
            require(len(tids)==1 and r.get('disposition') in ('correct','merge','hold') and r.get('after'),
                    '来件须明确处置、去向和改后值 '+rid)
            changes.append(dict(kind=r['disposition'],request_id=rid,from_id=origin['incoming_ref'],
                                to_id=tids[0],before={'text':origin['as_received']},
                                after={'text':r['after'],'term_id':tids[0]},reason=r['note'],
                                evidence_ids=records[tids[0]]['evidence_ids']))
    reviews=indexed(plan.get('reviews',[]),'term_id','评阅')
    if case.mode=='audit' and not partial:
        require(set(reviews)==set(case.old),'必须逐个原 ID 评阅')
    for k,r in reviews.items():
        texts(r,'finding decision',k)
        require(k in case.old and all(x in case.q for x in r.get('refs',[])), '复核未对准原件 '+k)
    updates={'library_version':version,'changes':changes,'reviews':list(reviews.values()),
             'responses':list(tickets.values()),'prior_checks':inspect_prior(case)}
    if prior_version:
        updates['parent_library_version']=prior_version
    return records,ev,updates


def evidence_stats(case, records, ev):
    by={}
    for tid,t in records.items():
        linked=[ev[e] for e in t['evidence_ids']]
        by[tid]={'languages':sorted({e['language'] for e in linked}),
                 'distinct_works':len({e['work_id'] for e in linked}),
                 'excerpts':len(linked)}
    return by


def library_files(case, records, ev, updates):
    version=updates['library_version']
    output={}
    for flag,name in [('collected','terms.json'),('pending','pending.json')]:
        output[name]={'library_version':version,'terms':[v for v in records.values() if v['status']==flag]}
    output['evidence.json']={'evidence':list(ev.values())}
    output['changes.json']=updates
    output['sources.json']={'sources':[
        {**s,'preparation_reading_scope':s['reading_scope'],
         'reading_scope':'本次仅读取离线卡内的题录、编者背景与列明的摘录。未打开外链或全文。',
         'read_excerpt_ids':[e['excerpt_id'] for e in s['excerpts']]}
        for s in case.src.values()]}
    return output
