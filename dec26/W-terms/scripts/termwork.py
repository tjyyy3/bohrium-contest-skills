"""Agent-facing CLI for grounded bilingual terminology work. Python 3.10+."""
import argparse
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from materials import (ROOT, SEVEN, Case, Problem, candidates, clean_json, compact,
                       data, digest, indexed, local, read_bytes, require)
from library import assemble, evidence_stats, inspect_prior, library_files, validate

FROZEN = '9488ff4a71ddcfffd2d01be3a5641af222abf40c6dbaea320657951c9600c184'
REVISION = '1.0'
CORE = ('materials.py','library.py','termwork.py')


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def print_json(obj):
    print(json.dumps(obj,ensure_ascii=False,separators=(',',':')))


def install(source,dest):
    source,dest=source.resolve(),dest.resolve()
    require(not dest.exists() and not dest.is_relative_to(source),'副本须在原包外，使用全新目录')
    manifest=read_bytes(source/'SHA256SUMS.txt','清单')
    if source==(ROOT/'public-task').resolve():
        require(digest(manifest)==FROZEN,'内置冻结清单发生变化')
    payload={'SHA256SUMS.txt':manifest}
    for line in manifest.decode('ascii').splitlines():
        sha,sep,name=line.partition('  ')
        require(sep and name not in payload,'清单行或文件名重复')
        original=local(source,name,source)
        require(original.relative_to(source).as_posix()==name,'非规范文件名')
        content=read_bytes(original,name)
        require(sha==digest(content),'清单不符 '+name)
        payload[name]=content
    require(len(payload)>1,'空清单')
    for name,b in payload.items():
        target=dest/name
        target.parent.mkdir(exist_ok=True,parents=True)
        with target.open('xb') as fh:
            fh.write(b)
        require(digest(target.read_bytes())==digest(b),'副本写入错误')
    print_json({'copied':len(payload),'manifest_sha256':digest(manifest)})


def show(case,section):
    if section=='case':
        print_json({'case':case.cfg,'basis':case.stamp,'issues':case.issues})
        print_json({'brief':case.docs['brief']})
        if case.mode=='maintain':
            print_json(case.docs['change_requests'])
        if case.mode!='build':
            print_json({'parent':case.prior.get('existing_library',{}).get('library_version'),
                        'prior_count':len(case.old),'prior_mechanical_findings':inspect_prior(case)})
    elif section=='rules':
        print(case.docs['instructions'])
        print(case.docs['output_requirements'])
    elif section in ('cards','extra','base'):
        keys=case.extra_ids if section=='extra' else case.base_ids if section=='base' else case.src
        for sid in keys:
            x=case.src[sid]
            print(sid,x['work_id'],x['citation'],x.get('label',''))
            print('准备者阅读范围',x['reading_scope'])
            print('背景',x.get('context_note',''))
            for q in x['excerpts']:
                print(q['excerpt_id'],q['language'],q['quote'],'｜',q['locator'])
    elif section=='prior':
        for t in case.old.values():
            print_json(t)
    elif section=='links':
        for e in case.old_ev.values():
            print(e['evidence_id'], e['support_type'], e.get('language',''),e['quote'],'｜',e['concept_note'])
    elif section=='suggest':
        print_json(candidates(case))
    elif section=='sources':
        for x in case.src.values():
            print(x['source_id'],x['work_id'],x['url'],x.get('edition',''),x.get('rights_id',''))
    else:
        raise Problem('未知视图')


def summary(case, files, plan, execution, partial):
    changes=files['changes.json']
    a,b=files['terms.json']['terms'],files['pending.json']['terms']
    ev=files['evidence.json']['evidence']
    study={r['work_id'] for r in ev}
    notes=['# '+case.cfg.get('title',case.cid),'',
           f"版本 {changes['library_version']} · {case.cid} · {case.mode} · "+('部分交稿' if partial else '已交稿'),'']
    if 'parent_library_version' in changes:
        notes.extend(['原件版本 '+changes['parent_library_version']+'。原件四个文件的摘要值见运行记录。',''])
    notes.extend([f"整理者收录 **{len(a)}** 项，待补证 **{len(b)}** 项。范围目标 {case.cfg['target_term_count']} 项。",
         f"共读取 {len(case.src)} 个入口，按文献身份归为 {len(case.works(case.src))} 部作品。"
         f"术语依据含 {len(ev)} 条关联，来自 {len(study)} 部作品。相同作品的多个入口只算一部。",'',
         '只使用本案离线片段。原文由证据编号回查，背景和释义为整理说明。未联网、未读图反演或复算实验。',''])
    if a or b:
        notes.extend(['## 编辑索引','','| ID | 中文记录 | 英文记录 | 状态 | 证据涉及作品 |',
                      '| --- | --- | --- | --- | ---: |'])
        for t in a+b:
            n=len({e['work_id'] for e in ev if e['term_id']==t['term_id']})
            fields=[str(k).replace('|','\\|').replace('\n',' ') for k in
                    (t['term_id'],t['zh'],t['en'],'收录' if t['status']=='collected' else '待核',n)]
            notes.append('| '+' | '.join(fields)+' |')
        notes.append('')
    if changes['responses']:
        notes.extend(['## 问题与回执',''])
        for r in changes['responses']:
            targets='、'.join(r.get('term_ids',[]))
            refs='、'.join(r.get('refs',[]))
            notes.extend(['**'+r['id']+'　'+r['outcome']+'**　'+targets,'',
                          r['note']+('　参见 '+refs+'。' if refs else ''),''])
    if changes['reviews']:
        notes.extend(['## 逐条审读',''])
        for r in changes['reviews']:
            notes.extend(['- **'+r['term_id']+'　'+r['decision']+'**　'+r['finding']])
        notes.append('')
    if changes['changes']:
        notes.extend(['## 变更去向',''])
        for c in changes['changes']:
            who=c.get('term_id') or c.get('from_id','')+' → '+c['to_id']
            notes.append('- '+who+'　'+c['reason'])
        notes.append('')
    notes.extend(['## 阅读限度与后续工作',''])
    for t in b:
        notes.append('- '+t['term_id']+'　'+t['need'])
    for entry in plan.get('limitations',[]):
        notes.append('- '+entry)
    for issue in execution['issues']:
        notes.append('- '+issue['status']+'　'+issue['object']+'　'+issue['reason'])
    if partial:
        notes.append('- 缺少可靠的完整结果。请先核对材料及剩余预算，在新副本重新开始。')
    notes.extend(['','本案按输入规定独立计步。自动检查覆盖位置、引用和版本结构，学术适用性仍需结合原文判断。'])
    return ('\n'.join(notes)+'\n').encode()


def emit(case, state, plan, result, partial=False):
    records,ev,updates=result
    obj=library_files(case,records,ev,updates)
    files={k:data(v) for k,v in obj.items()}
    run={'mode':case.mode,'case_id':case.cid,'scope':case.cfg['subfield'],
         'execution':state['execution'],'agent':state['agent'],'model':state['agent'],
         'tools':['termwork.py '+REVISION,'Python '+platform.python_version()+' standard library'],
         'code_sha256':state['code'],'network':False,'network_note':'仅本地输入。网址只作题录。',
         'start_utc':state['start'],'input_sha256':case.files,'basis':case.stamp,
         'material_version':case.cfg.get('material_version','未标版本'),
         'entry_count':len(case.src),'distinct_work_count':len(case.works(case.src)),
         'read_excerpt_ids':list(case.q),'human_revision':[],
         'decision_input_sha256':state.get('decision_hash','未提供'),
         'issues':case.issues+state.get('issues',[]),'limitations':plan.get('limitations',[]),
         'agent_steps':len(state['actions']),'steps':state['actions'],
         'step_definition':'一次当案工具调用计一步，起草和修订判断随相应预检或交稿调用记录。外层进程排队时间不计。独立验收不计入。',
         'budget':{k:case.profile[k] for k in ('max_agent_steps','max_wall_minutes')},
         'completed':not partial,'status':'partial' if partial else 'complete',
         'editorial_intervention':'无人工改动。原始输出保存在 raw/snapshot.json。'}
    files['summary.md']=summary(case,obj,plan,run,partial)
    run['end_utc']=stamp()
    run['elapsed_seconds']=round(time.time()-state['started'],3)
    run['clock_basis']='自本案首次命令进入工具起，至交稿内容生成。末尾持久化和独立校验不计入。'
    files['run-log.json']=data(run)
    require(set(files)==set(SEVEN),'交付清单有误')
    raw=data({'format':'utf8-verbatim-v1','case_id':case.cid,
              'files':{k:{'sha256':digest(files[k]),'text':files[k].decode()} for k in SEVEN}})
    require(max(map(len,[*files.values(),raw]))<500000,'文件超出体积上限')
    require(not case.out.exists(),'结果已存在，请用新工作目录')
    (case.out/'raw').mkdir(parents=True)
    (case.out/'raw'/'snapshot.json').write_bytes(raw)
    for k,b in files.items():
        (case.out/k).write_bytes(b)
    print_json({'case':case.cid,'version':updates['library_version'],'completed':not partial,
                'steps':run['agent_steps'],'seconds':run['elapsed_seconds'],'terms':len(obj['terms.json']['terms']),
                'pending':len(obj['pending.json']['terms']),'changes':len(updates['changes']),
                'evidence':len(ev),'snapshot_bytes':len(raw),'snapshot_sha256':digest(raw)})


def snapshot(folder,check=True):
    packed=clean_json(read_bytes(folder/'raw'/'snapshot.json','快照'),'快照')
    require(packed['format']=='utf8-verbatim-v1' and set(packed['files'])==set(SEVEN),'快照缺件')
    payload={}
    for name,record in packed['files'].items():
        b=record['text'].encode()
        require(digest(b)==record['sha256'],'快照内部校验失败 '+name)
        if check:
            require(b==read_bytes(folder/name,name),'发布件与首次版本不同 '+name)
        payload[name]=b
    return payload


def restore(folder,dest):
    require(not dest.exists(),'还原目标须不存在')
    payload=snapshot(folder,False)
    dest.mkdir(parents=True)
    for name,b in payload.items():
        (dest/name).write_bytes(b)
    print_json({'restored':len(payload),'same_bytes':True})


def find(folder,query):
    needle=compact(query)
    require(needle,'需提供词形或编号')
    count=0
    evidence=indexed(clean_json(read_bytes(folder/'evidence.json','证据'),'证据')['evidence'],'evidence_id','证据')
    for name in ('terms.json','pending.json'):
        for row in clean_json(read_bytes(folder/name,name),name)['terms']:
            labels=[row['term_id'],row['zh'],row['en']]+[a['form'] for a in row['aliases']]
            if any(needle in compact(k) for k in labels):
                print_json(row)
                for key in row['evidence_ids']:
                    e=evidence[key]
                    print(e['excerpt_id'],e['work_id'],e['locator'],e['quote'])
                count+=1
    print_json({'matches':count})


def verify(case,folder,plan_file):
    require(not case.issues,'缺少输入，不能验收')
    payload=snapshot(folder)
    obj={k:clean_json(v,k) for k,v in payload.items() if k in SEVEN[:5]}
    allrows=obj['terms.json']['terms']+obj['pending.json']['terms']
    rec=indexed(allrows,'term_id','词条')
    ev=indexed(obj['evidence.json']['evidence'],'evidence_id','证据')
    validate(case,rec,ev)
    for file,expected in [('terms.json','collected'),('pending.json','pending')]:
        require(all(t['status']==expected for t in obj[file]['terms']), '两表状态错置')
    require(set(rec) >= set(case.old)-{c['from_id'] for c in obj['changes.json']['changes']
            if c['kind']=='merge'}, '原件存在未追踪编号')
    if plan_file:
        raw=read_bytes(plan_file,'判断记录')
        action=clean_json(raw,'判断记录')
        check=library_files(case,*assemble(case,action))
        for name in SEVEN[:5]:
            require(data(check[name])==payload[name],'回放与原始输出不符 '+name)
        expect=summary(case,check,action,{'issues':case.issues},False)
        require(expect==payload['summary.md'],'说明与判断记录不同')
    print_json({'verified':case.cid,'snapshot':len(payload),'matched_content_files':6 if plan_file else 0,
                'linked_evidence':len(ev),'editions':len(case.works(case.src)),'previous_ids':len(case.old)})


def code_hashes():
    return {n:digest((Path(__file__).parent/n).read_bytes()) for n in CORE}


def begin(case, start, now, args):
    require(not case.state.exists(),'此案已开始，不能重置计时。请用 view、check 或 finish')
    case.state.mkdir()
    replay=args.command=='replay'
    return dict(started=start,start=now,actions=[],code=code_hashes(),
                execution='decision_replay' if replay else 'agent_editor',
                agent='未调用模型，仅脚本重放已有判断' if replay else args.agent)


def save_state(case,state):
    (case.state/'progress.json').write_bytes(data(state))


def cutoff(case,state,reserve=False):
    over=time.time()-state['started']>=case.profile['max_wall_minutes']*60
    used=len(state['actions'])
    return over or used>case.profile['max_agent_steps'] or (reserve and used>=case.profile['max_agent_steps'])


def partial_result(case,state,reason):
    state.setdefault('issues',[]).append(dict(status='unread',object='未完成部分',reason=reason))
    saved=case.state/'checked.json'
    if saved.is_file() and not case.issues:
        raw=saved.read_bytes()
        plan=clean_json(raw,'上次预检')
        if plan.get('basis')==case.stamp:
            state['decision_hash']=digest(raw)
            result=assemble(case,plan)
            emit(case,state,plan,result,True)
            return
    plan={'limitations':[reason]}
    empty={'library_version':'incomplete','changes':[],'responses':[],'reviews':[],
           'prior_checks':inspect_prior(case)}
    emit(case,state,plan,({},{},empty),True)


def live(a,start,now):
    case=Case(a.input)
    require(not case.entry.is_relative_to((ROOT/'public-task').resolve()),'内置原件只读，先 init')
    require(not case.out.exists(),'该案已有交付，另建副本')
    if a.command in ('start','replay'):
        state=begin(case,start,now,a)
    else:
        state=clean_json(read_bytes(case.state/'progress.json','会话状态'),'会话状态')
        require(code_hashes()==state['code'],'执行期间代码变化，请在新副本重试')
    action={'step':len(state['actions'])+1,'command':a.command,'at_utc':now}
    if getattr(a,'section',None):
        action['section']=a.section
    state['actions'].append(action)
    save_state(case,state)
    try:
        case.read()
        require(state.setdefault('basis',case.stamp)==case.stamp,'工作副本的输入在本案中途改变')
        print_json({'case':case.cid,'step':len(state['actions']),'elapsed_s':round(time.time()-state['started'],2),
                    'remaining_steps':case.profile['max_agent_steps']-len(state['actions'])})
        if case.issues or cutoff(case,state,reserve=a.command in ('start','view')):
            action['result']='partial'
            print_json({'issues':case.issues})
            partial_result(case,state,'输入缺件或已到预算上限。只保留此前验证过的内容。')
            return 3
        if a.command in ('start','view'):
            show(case,'case' if a.command=='start' else a.section)
            action['result']='read'
            return 0
        raw=read_bytes(a.plan,'判断记录')
        action['decision_sha256']=digest(raw)
        state['decision_hash']=digest(raw)
        plan=clean_json(raw,'判断记录')
        result=assemble(case,plan)
        rec,ev,updates=result
        if cutoff(case,state):
            action['result']='partial'
            partial_result(case,state,'到达时间上限，当前操作未交稿。')
            return 3
        if a.command=='check':
            (case.state/'checked.json').write_bytes(raw)
            action['result']='validated'
            print_json({'evidence_check':evidence_stats(case,rec,ev),
                        'changes':[(c['kind'],c.get('term_id') or c.get('from_id')) for c in updates['changes']],
                        'prior_mechanical_findings':updates['prior_checks'],
                        'unlinked_excerpts':sorted(set(case.q)-{e['excerpt_id'] for e in ev.values()})})
            if cutoff(case,state,True):
                partial_result(case,state,'已到步数上限，留存本次检查结果。')
                return 3
            return 0
        action['result']='validated'
        emit(case,state,plan,result)
        return 0
    except (Problem,KeyError,TypeError,ValueError,OSError) as err:
        action['result']='failed'
        action['error']=err.issue if isinstance(err,Problem) else {'type':type(err).__name__}
        if cutoff(case,state,True) and hasattr(case,'stamp') and not case.out.exists():
            partial_result(case,state,'操作失败并达到上限，保留已有结果。')
        raise
    finally:
        save_state(case,state)


def cli():
    ap=argparse.ArgumentParser(description='Offline literature cards → reviewed, traceable terminology.')
    sub=ap.add_subparsers(dest='command',required=True)
    sub_init=sub.add_parser('init',help='copy a checked public task to a new workspace')
    sub_init.add_argument('dest',type=Path)
    sub_init.add_argument('--source',type=Path,default=ROOT/'public-task')
    for name in ('start','view','check','finish','replay','verify'):
        cmd=sub.add_parser(name)
        cmd.add_argument('input',type=Path)
        if name=='start':
            cmd.add_argument('--agent',required=True,help='actual editor model/version')
        if name=='view':
            cmd.add_argument('section',choices=['case','rules','cards','base','extra','prior','links','suggest','sources'])
        if name in ('check','finish','replay'):
            cmd.add_argument('plan',type=Path)
        if name=='verify':
            cmd.add_argument('--folder',type=Path)
            cmd.add_argument('--plan',type=Path)
    for name in ('restore','find'):
        cmd=sub.add_parser(name)
        cmd.add_argument('folder',type=Path)
        if name=='restore':
            cmd.add_argument('dest',type=Path)
        else:
            cmd.add_argument('query')
    args=ap.parse_args()
    if args.command=='init':
        install(args.source,args.dest)
    elif args.command=='restore':
        restore(args.folder,args.dest)
    elif args.command=='find':
        find(args.folder,args.query)
    elif args.command=='verify':
        case=Case(args.input).read()
        verify(case,args.folder or case.out,args.plan)
    else:
        return live(args,time.time(),stamp())
    return 0


if __name__=='__main__':
    try:
        raise SystemExit(cli())
    except Problem as error:
        print_json(error.issue)
        raise SystemExit(2)
    except (KeyError,TypeError,ValueError,AttributeError,IndexError,OSError) as error:
        print_json({'status':'access_failed' if isinstance(error,OSError) else 'invalid',
                    'reason':'输入格式或本地读写错误','detail':type(error).__name__})
        raise SystemExit(2)
