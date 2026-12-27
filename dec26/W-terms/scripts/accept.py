"""Repeatable offline acceptance tests for the included, frozen edition only."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
import platform
import subprocess
import sys
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

import library
import materials
import termwork

ROOT=Path(__file__).resolve().parents[1]
FROZEN=ROOT/'public-task'
CASES=('C02','C01','C03')
PAPERS=('terms.json','pending.json','sources.json','evidence.json','changes.json','summary.md')
ALL=(*PAPERS, 'run-log.json')
FREEZE='c5f9877ae775af8f83de8e5fe05690d1ad277a41'
URL='https://github.com/tjyyy3/bohrium-contest-skills/tree/main/dec26/W-terms'
PROGRAM=Path(__file__).with_name('termwork.py')


def expect(condition,where):
    if not condition:
        raise ValueError(where)


def get(p):
    return json.loads(p.read_bytes().decode('utf-8'))


def sha(x):
    return hashlib.sha256(x).hexdigest()


def cli(*args,expected=0,program=PROGRAM):
    # The probe applies to the tested CLI process, not the surrounding OS.
    probe="""import runpy,sys
from pathlib import Path
def offline(name,args):
    if name.startswith(('socket.','http.client.','urllib.Request')):
        raise RuntimeError('offline test: '+name)
sys.addaudithook(offline)
sys.argv=sys.argv[1:]
sys.path.insert(0,str(Path(sys.argv[0]).parent))
runpy.run_path(sys.argv[0],run_name='__main__')
"""
    res=subprocess.run([sys.executable,'-I','-B','-X','utf8','-c',probe,str(program),*map(str,args)],
                       capture_output=True,timeout=45)
    output=res.stdout.decode('utf8')
    expect(res.returncode==expected,'CLI '+str(args[0])+' '+str(res.returncode)+' '+output[:350]+res.stderr.decode('utf8')[:200])
    return output


def verify_frozen():
    inventory=(FROZEN/'SHA256SUMS.txt').read_bytes()
    expect(sha(inventory)==termwork.FROZEN,'frozen inventory')
    expected={row[66:]:row[:64] for row in inventory.decode('ascii').splitlines()}
    actual={f.relative_to(FROZEN).as_posix():sha(f.read_bytes()) for f in FROZEN.rglob('*') if f.is_file()}
    expect(actual==dict(expected,**{'SHA256SUMS.txt':termwork.FROZEN}) and len(actual)==12,'frozen paths or bytes')
    return actual


def independent(cid,source,archive,parent):
    cfg=get(source/'cases'/cid/'input.json')
    original=get(source/'materials'/'sources.json')['sources']
    if 'supplemental_source_index' in cfg:
        original+=get(source/'cases'/cid/cfg['supplemental_source_index'])['sources']
    old_cards={s['source_id']:s for s in original}
    cards=get(archive/'sources.json')['sources']
    expect(len(old_cards)==len(original)==len(cards),'source count')
    expect({c['source_id'] for c in cards}==set(old_cards),'source identity')
    grouped=defaultdict(set)
    anchors={}
    for s in cards:
        sid=s['source_id']
        x=old_cards[sid]
        for key,v in x.items():
            k='preparation_reading_scope' if key=='reading_scope' else key
            expect(s.get(k)==v,'source field '+sid+' '+k)
        identity=x.get('doi',x.get('report_number')).casefold()
        grouped[identity].add(s['work_id'])
        for e in x['excerpts']:
            expect(e['excerpt_id'] not in anchors,'excerpt collision')
            anchors[e['excerpt_id']]=(sid,s['work_id'],e)
    expect(all(len(w)==1 for w in grouped.values()) and len({x['work_id'] for x in cards})==len(grouped),'work alias error')
    a,b=(get(archive/f) for f in ('terms.json','pending.json'))
    expect(a['library_version']==b['library_version'],'version')
    entries=a['terms']+b['terms']
    records={r['term_id']:r for r in entries}
    expect(len(entries)==len(records),'term duplication')
    links=get(archive/'evidence.json')['evidence']
    ids={e['evidence_id']:e for e in links}
    expect(len(ids)==len(links),'evidence duplication')
    for e in links:
        sid,wid,x=anchors[e['excerpt_id']]
        expect(sid==e['source_id'] and wid==e['work_id'] and all(e[k]==v for k,v in x.items()),'literal anchor '+e['evidence_id'])
        expect(e['evidence_id'] in records[e['term_id']]['evidence_ids'],'orphan evidence')
    for flag,rows in [('collected',a['terms']),('pending',b['terms'])]:
        for t in rows:
            tid=t['term_id']
            expect(t['status']==flag and t['subfield']==cfg['subfield'],'status '+tid)
            items=[ids[x] for x in t['evidence_ids']]
            expect(all(i['term_id']==tid for i in items),'reverse '+tid)
            if flag=='pending':
                expect(t.get('need') and t['status_reason'],'pending rationale')
            else:
                expect({i['language'] for i in items if i['support_type']=='bilingual_mapping'}=={'zh','en'},'mapping '+tid)
                for lang in ('zh','en'):
                    anchor=t['heads'][lang]
                    expect(any(i['excerpt_id']==anchor and i['language']==lang for i in items),'head '+tid)
    delta=get(archive/'changes.json')
    expect(delta['library_version']==a['library_version'],'change version')
    if cfg['mode']=='build':
        brief=get(source/'cases'/cid/cfg['brief'])
        questions={r['id'] for r in brief['topics']}|{brief['loose_note']['id']}
    elif cfg['mode']=='audit':
        questions={r['id'] for r in cfg['review_questions']}
        expect({x['term_id'] for x in delta['reviews']}==set(parent),'review coverage')
        for r in delta['reviews']:
            expect(set(r['refs'])<=anchors.keys(),'review reference')
    else:
        todo=get(source/'cases'/cid/cfg['change_requests'])['requests']
        questions={r['request_id'] for r in todo}
        intake={r['incoming_ref']:r for r in todo if 'incoming_ref' in r}
        routed={c['from_id']:c for c in delta['changes'] if 'from_id' in c}
        expect(set(intake)==set(routed),'intake routes')
        for key,item in intake.items():
            route=routed[key]
            expect(route['before']['text']==item['as_received'] and route['to_id'] in records,'route '+key)
    expect(questions=={r['id'] for r in delta['responses']},'response coverage')
    for reply in delta['responses']:
        expect(set(reply['term_ids'])<=records.keys() and set(reply['refs'])<=anchors.keys(),'response references')
    if parent:
        expect(set(parent)<=set(records),'lost ID')
        reconstructed=deepcopy(parent)
        old_notes={e['evidence_id']:e['concept_note'] for e in get(ROOT/'C02'/'evidence.json')['evidence']}
        changed_notes=set()
        for c in delta['changes']:
            if 'term_id' not in c:
                continue
            tid=c['term_id']
            target=reconstructed.setdefault(tid,{})
            for k,v in c['before'].items():
                if k!='support_notes':
                    expect(target[k]==v,'before '+tid+' '+k)
                else:
                    for evkey,old_note in v.items():
                        expect(old_notes[evkey]==old_note and ids[evkey]['concept_note']==c['after'][k][evkey],'note change')
                        changed_notes.add(evkey)
            target.update({k:v for k,v in c['after'].items() if k!='support_notes'})
        expect(reconstructed==records,'patch differs from released records')
        expect({i for i in ids.keys() & old_notes.keys() if ids[i]['concept_note']!=old_notes[i]}==changed_notes,'unreported evidence changes')
    snapshot=get(archive/'raw'/'snapshot.json')
    expect(set(snapshot['files'])==set(ALL) and snapshot['case_id']==cid,'snapshot inventory')
    for name,member in snapshot['files'].items():
        body=(archive/name).read_bytes()
        expect(member['text'].encode()==body and member['sha256']==sha(body),'snapshot member '+name)
    info={'case_id':cid,'version':a['library_version'],'collected':len(a['terms']),'pending':len(b['terms']),
          'entries':len(cards),'distinct_works':len(grouped),'excerpt_pool':len(anchors),
          'evidence_links':len(links),'quoted_excerpts':len({e['excerpt_id'] for e in links}),
          'support_types':dict(Counter(x['support_type'] for x in links)),
          'reviewed_ids':len(delta['reviews']),'responses':len(delta['responses']),
          'changes':dict(Counter(x['kind'] for x in delta['changes'])),
          'snapshot_sha256':sha((archive/'raw'/'snapshot.json').read_bytes()),
          'original_file_sha256':{k:sha((archive/k).read_bytes()) for k in ALL}}
    return records,info



class ReadingCheck(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=set()
        self.jumps=[]
        self.excerpts=[]
        self.headings=0
        self.inside=False

    def handle_starttag(self,tag,attrs):
        attr=dict(attrs)
        expect('src' not in attr,'remote rendering dependency')
        if 'id' in attr:
            expect(attr['id'] not in self.ids,'duplicate HTML id')
            self.ids.add(attr['id'])
        if tag=='a':
            expect(attr['href'].startswith('#'),'outbound automatic jump')
            self.jumps.append(attr['href'][1:])
        if tag=='article':
            self.headings+=1
        if tag=='blockquote':
            self.inside=True

    def handle_data(self,text):
        if self.inside:
            self.excerpts.append(text)

    def handle_endtag(self,tag):
        if tag=='blockquote':
            self.inside=False


def reader_test(root,cid,rows):
    dst=root/(cid+'.html')
    cli(ROOT/cid,dst,program=ROOT/'scripts'/'desk.py')
    html=ReadingCheck()
    html.feed(dst.read_text(encoding='utf8'))
    html.close()
    expect(set(html.jumps)<=html.ids and html.headings==len(rows),'broken reading link')
    collected=[e['quote'] for s in get(ROOT/cid/'sources.json')['sources'] for e in s['excerpts']]
    expect(Counter(collected)==Counter(html.excerpts),'reading excerpts')
    return dict(article_count=html.headings,internal_targets=len(html.jumps),quoted_passages=len(collected))


def search_test(records):
    trials=[]
    for status in ('collected','pending'):
        row=next(t for t in records.values() if t['status']==status)
        trials.append((row['term_id'],row))
    variant=next(t for t in records.values() if t['aliases'] and t['status']=='collected')
    trials.append((variant['aliases'][0]['form'].upper(),variant))
    formula=next(t for t in records.values() if materials.forms(t['en'])!=t['en'].lower())
    trials.append((materials.compact(formula['en']),formula))
    for term,row in trials:
        lines=cli('find',ROOT/'C03',term).splitlines()
        found=[json.loads(line) for line in lines if line.startswith('{"term_id"')]
        expect(row in found,'missed record '+row['term_id'])
    return len(trials)

def negative_tests(root,stage):
    """Faults are injected only into in-memory copies. A missing-prerequisite test has its own workspace."""
    rejected={}
    def reject(name,callback,expected='invalid'):
        try:
            callback()
        except materials.Problem as err:
            expect(err.issue['status']==expected,name+' unexpected status')
            rejected[name]=err.issue['status']
            return
        raise ValueError('fault went undetected '+name)
    case=materials.Case(stage/'cases'/'C02'/'input.json').read()
    plan=get(ROOT/'decisions'/'C02.json')
    records,evidence,_=library.assemble(case,plan)
    for field in ('quote','locator','language','source_id','work_id','excerpt_id','term_id'):
        changed=deepcopy(evidence)
        next(iter(changed.values()))[field]+='!'
        reject('tamper_'+field,lambda:library.validate(case,records,changed))
    changed=deepcopy(records)
    next(iter(changed.values()))['evidence_ids']=[]
    reject('broken_reverse_link',lambda:library.validate(case,changed,evidence))
    changed=deepcopy(records)
    next(iter(changed.values()))['heads']['en']='unknown'
    reject('lost_head_anchor',lambda:library.validate(case,changed,evidence))
    changed=deepcopy(plan)
    changed['basis']='0'*64
    reject('stale_action',lambda:library.assemble(case,changed))
    changed=deepcopy(plan)
    changed['tickets'].pop()
    reject('unanswered_question',lambda:library.assemble(case,changed))
    changed=deepcopy(plan)
    group=next(g for op in changed['edits'] for g in op.get('support',[]) if g[0]=='bilingual_mapping')
    group[1]=group[1][:1]
    reject('one_language_mapping',lambda:library.assemble(case,changed))
    cards=get(stage/'cases'/'C03'/'supplement.json')['sources']
    repeated=next(s for i,s in enumerate(cards) if s['work_id'] in {t['work_id'] for t in cards[:i]})
    repeated['work_id']+='-duplicate'
    reject('count_same_doi_twice',lambda:materials.catalogue(cards))
    reject('invalid_utf8',lambda:materials.clean_json(bytes([255]),'测试'), 'access_failed')
    reject('duplicate_json_key',lambda:materials.clean_json(b'{"a":1,"a":2}','测试'))
    reject('remote_input',lambda:materials.local(stage,case.src[case.base_ids[0]]['url'],stage))
    reject('out_of_tree',lambda:materials.local(stage,'../outside.json',stage))
    reject('overwrite_original',lambda:termwork.install(FROZEN,stage))
    require_time=termwork.cutoff(case,{'started':0,'actions':[]})
    require_step=termwork.cutoff(case,{'started':termwork.time.time(),'actions':[{}]*case.profile['max_agent_steps']},True)
    expect(require_time and require_step,'budget threshold')
    early=root/'prereq'
    cli('init',early)
    first=early/'cases'/'C01'
    result=cli('start',first/'input.json','--agent','缺件验收，未调用模型',expected=3)
    events=[json.loads(s) for s in result.splitlines() if s.strip()]
    expect(events[-1]['completed'] is False and events[-1]['terms']==0,'missing prerequisite should stop')
    missing=[i for e in events for i in e.get('issues',[]) if i['status']=='missing']
    expect(len(missing)==4,'four missing parent files')
    expect(all((first/'outputs'/'C01'/k).is_file() for k in ALL),'partial output contract')
    return {'rejected':rejected,'budget_unit_checks':{'time':require_time,'steps':require_step},
            'missing_parent':{'diagnosed':len(missing),'result':'partial','terms':0}}


def run(root):
    start=datetime.now(timezone.utc).isoformat(timespec='seconds')
    expect(not root.exists() and not root.is_relative_to(ROOT),'使用作品包外不存在的新目录')
    root.mkdir(parents=True)
    frozen=verify_frozen()
    stage=root/'repeat'
    cli('init',stage)
    results=[]
    baseline={}
    for cid in CASES:
        case_file=stage/'cases'/cid/'input.json'
        plan=ROOT/'decisions'/(cid+'.json')
        result=cli('replay',case_file,plan)
        event=json.loads(result.splitlines()[-1])
        expect(event['completed'] and event['steps']<=40 and event['seconds']<1200,'replay limit')
        archive=ROOT/cid
        rows,info=independent(cid,FROZEN,archive,baseline)
        if cid=='C02':
            baseline=rows
        info['decision_sha256']=sha(plan.read_bytes())
        info['reading_page']=reader_test(root,cid,rows)
        other=case_file.parent/'outputs'/cid
        expect(all((archive/f).read_bytes()==(other/f).read_bytes() for f in PAPERS),'replay mismatch '+cid)
        cli('verify',case_file,'--folder',archive,'--plan',plan)
        restored=root/'restored'/cid
        cli('restore',archive,restored)
        expect(all((archive/f).read_bytes()==(restored/f).read_bytes() for f in ALL),'restore mismatch '+cid)
        info['restored_identical']=len(ALL)
        info['replayed_identical']=len(PAPERS)
        results.append(info)
        print(cid,'replay',len(PAPERS),'restore',len(ALL),'links',info['evidence_links'],'works',info['distinct_works'],flush=True)
    search_count=search_test(rows)
    negative=negative_tests(root,stage)
    expect((ROOT/'GITHUB_URL.txt').read_bytes()==(URL+'\n').encode(),'project URL bytes')
    files=[p for p in ROOT.rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    expect(len(files)<50 and max(p.stat().st_size for p in files)<500000,'pack cap')
    expect(all((ROOT/name).is_file() for name in ('SKILL.md','SUBMISSION.md','README.md','GITHUB_URL.txt')),'root handoff files')
    expected={'terms.json','pending.json','sources.json','evidence.json','summary.md','run-log.json','changes.json','raw/snapshot.json'}
    for cid in CASES:
        present={p.relative_to(ROOT/cid).as_posix() for p in files if (ROOT/cid) in p.parents}
        expect(present==expected,'extra or missing case output '+cid)
    for f in files:
        expect(f.suffix in ('.md','.py','.txt','.json'),'unexpected file type '+f.name)
        f.read_bytes().decode('utf8')
    expect(verify_frozen()==frozen,'original mutated')
    report={'scope':'本地离线验收。重放使用既有编辑判断。只比较六件内容，实时时间与调用方式不要求一致。快照恢复比较全部七件。未作基础模型对照。',
            'started_utc':start,'finished_utc':datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'python':platform.python_version(),'freeze_commit':FREEZE,'frozen_input_sha256':frozen,
            "tested_script_sha256":{p.name:sha(p.read_bytes()) for p in sorted((ROOT/'scripts').glob('*.py'))},
            'matched_search_queries':search_count,
            'replay_network_probe':'tested CLI subprocesses reject Python socket, http.client and urllib.Request audit events',
            'cases':results,'failure_probes':negative,'result':'pass'}
    (root/'verification.json').write_bytes(materials.data(report))
    print('PASSED',len(negative['rejected']),'rejections, two budget boundary checks, partial failure when parent is missing')
    print('verification.json',sha(materials.data(report)))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Check the archived edition in a fresh external directory')
    parser.add_argument('dest',type=Path)
    run(parser.parse_args().dest.resolve())
