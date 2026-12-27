"""Run the original synthetic six-document example. Write only to --dest."""
import argparse
import json
import subprocess
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent

def read(p):
    return json.loads(p.read_text(encoding='utf-8'))

def ensure(check,why):
    if not check:
        raise RuntimeError(why)

def run(dest,review,expected):
    out=dest/'out'
    args=[sys.executable,'-X','utf8','-B',str(HERE/'run.py'),'--input',str(ROOT/'example'),
          '--work',str(dest/'work'),'--out',str(out),'--review',str(review)]
    r=subprocess.run(args,capture_output=True,encoding='utf-8',timeout=30)
    ensure(r.returncode==expected,r.stdout+r.stderr)
    if not expected:
        subprocess.run(args+['--check'],check=True,timeout=30,capture_output=True)
        subprocess.run([sys.executable,'-X','utf8','-B',str(HERE/'contract.py'),'--input',str(ROOT/'example'),
                        '--result',str(out/'result.json')],check=True,timeout=30,capture_output=True)
    return read(out/'result.json')

def summarize(result):
    cells=[c for row in result['comparison_matrix'] for c in row['cells'].values()]
    return {'status':result['status'],'cell_count':len(cells),
            'reported':sum(c['status']=='reported' for c in cells),
            'references':len(result['evidence']),
            'pairs':dict(Counter(p['status'] for p in result['comparability_pairs'])),
            'point_differences':result['synthesis']['quantitative_pairs']}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--dest',type=Path,required=True,help='a separate directory outside the skill')
    dest=ap.parse_args().dest.resolve()
    if dest.is_relative_to(ROOT):
        ap.error('choose a directory outside the skill')
    dest.mkdir(parents=True,exist_ok=True)
    review=ROOT/'review.example.json'
    common={k:v for k,v in read(review).items() if k in ('scope','where','roles','match','vary','difference','fields')}
    minimal=dest/'settings.json'
    minimal.write_text(json.dumps(common,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    raw=run(dest/'auto',minimal,1)
    checked=run(dest/'reviewed',review,0)
    for k in ('input_id','field_definitions','alignment_fields','role_map'):
        ensure(raw[k]==checked[k],k+' mismatch between runs')
    ensure(not raw['synthesis']['quantitative_pairs'],'unexpected unreviewed contrast')
    rows={r['row_id']:r for r in checked['comparison_matrix']}
    eligible=set()
    results=[]
    for pair in checked['comparability_pairs']:
        if 'difference' not in pair:
            continue
        ensure(pair['status']=='comparable' and all(v=='matched' for v in pair['tests'].values()),'unchecked pair')
        left,right=pair['left'],pair['right']
        eligible.update([left,right])
        a,b=[Decimal(rows[k]['cells']['result']['value'].rstrip('%')) for k in (left,right)]
        ensure(a-b==Decimal(pair['difference']['left_minus_right']),'difference mismatch')
        results.append([left,right,str(a-b)])
    ensure(results and len(results)==len(eligible)*(len(eligible)-1)//2,'not one fully connected comparison set')
    summary={'example':'Synthetic | descriptive only','auto':summarize(raw),'reviewed':summarize(checked),
             'estimates':{k:rows[k]['cells']['result']['value'] for k in rows},
             'eligible':sorted(eligible),'left_minus_right_pp':results}
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    print(str(dest/'reviewed'/'out'/'comparison.md'))

if __name__=='__main__':
    main()
