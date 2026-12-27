"""Build a standalone reading copy from one case, with one occurrence per excerpt."""
import argparse
import html
import json
from collections import defaultdict
from pathlib import Path

import library
from materials import ROOT, catalogue, indexed, require

STYLE = """
:root{--paper:#faf9f5;--ink:#172c36;--sub:#455960;--line:#d6ddd9;--accent:#036557;--muted:#e6f1ec;--amber:#874814}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.75 system-ui,"Microsoft YaHei",sans-serif}
.wrap{max-width:1160px;margin:auto;padding:2rem clamp(1rem,4vw,3rem)}
h1,h2,h3,p{margin:0 0 .65rem}h1,h2{line-height:1.25;letter-spacing:-.02em}
h1{font-size:clamp(1.8rem,4vw,2.8rem);font-family:Georgia,"Songti SC",SimSun,serif}
h2{font-size:1.65rem}h3{font-size:1rem;margin-top:1.2rem}
header{padding:1rem 0 1.2rem;border-bottom:3px solid var(--ink)}
small,.note,nav a span{font-size:.875rem;color:var(--sub)}
.eyebrow,code,.ref{font:600 .82rem/1.55 ui-monospace,Consolas,monospace;letter-spacing:.01em}
.eyebrow{color:var(--accent);margin-bottom:1rem}header a{margin-right:1.5rem}
main{display:grid;grid-template-columns:minmax(235px,28%) minmax(0,1fr);gap:clamp(1.5rem,4vw,3.6rem);align-items:start}
aside{position:sticky;top:0;max-height:100vh;overflow:auto;padding:1.5rem .35rem 1.5rem 0}
input,select{border:1px solid #899e97;color:inherit;background:white;border-radius:4px;padding:.65rem;width:100%;font:inherit;margin:.25rem 0}
:focus-visible{outline:3px solid #cd7629;outline-offset:3px}
nav{margin-top:.6rem}nav a{display:block;padding:.55rem 0;text-decoration:none;border-bottom:1px solid var(--line)}
nav a span{display:block;font-weight:400;line-height:1.45}
a{color:var(--accent);text-underline-offset:.2rem;font-weight:600}
nav a:hover,summary:hover{background:var(--muted)}.ref{display:inline-block;margin:.12rem .25rem .12rem 0;padding:.16rem .35rem;background:var(--muted)}
article,section{padding:1.65rem 0;border-bottom:1px solid var(--line);scroll-margin-top:1rem;overflow-wrap:anywhere}
article:target,section:target{box-shadow:inset 4px 0 var(--accent);padding-left:1rem}
.flag{color:var(--accent);font-size:.91rem;font-weight:700}.openq .flag,.openq h2,nav a.openq{color:var(--amber)}
.english{font:1.24rem/1.4 Georgia,serif;margin-top:-.3rem;color:var(--sub)}
ul{margin:.3rem 0;padding-left:1.3rem}li{margin-bottom:.45rem}
details{margin:.9rem 0 .2rem;border-top:1px solid var(--line);padding-top:.4rem}
summary{cursor:pointer;color:var(--accent);font-weight:600}
blockquote{margin:.6rem 0;padding:.6rem .85rem;border-left:3px solid var(--accent);background:#fff;font:1.1rem/1.5 Georgia,"Microsoft YaHei",sans-serif}
code{white-space:pre-wrap;word-break:break-all}
#sources,#actions{margin-top:2rem;border-top:2px solid var(--ink)}
.line{padding:.9rem 0;border-bottom:1px dotted #a6b4ad;scroll-margin-top:1rem}
.line:target{background:#f9edce;padding:.8rem}
[hidden]{display:none!important}
@media(max-width:720px){main{display:block}aside{position:static;max-height:none}nav{max-height:220px;overflow:auto}}
@media print{aside,header a,.back{display:none}main{display:block}body{font-size:10pt}article,.line{break-inside:avoid}details>*{display:block}}
"""
JS = r"""
const search = document.getElementById('query');
const choice = document.getElementById('status');
const rows = Array.from(document.querySelectorAll('article[data-name]'));
function norm(text){return text.normalize('NFKC').toLowerCase().replace(/[\s/·_\-‐‑‒–—−]/gu,'')}
function filter(){
  const wanted=norm(search.value);
  let n=0;
  for(const row of rows){
    const hit=(!choice.value || row.dataset.state===choice.value)&&norm(row.dataset.name).includes(wanted);
    row.hidden=!hit;
    document.getElementById('nav-'+row.id).hidden=!hit;
    if(hit)n++;
  }
  document.getElementById('count').textContent=n+' / '+rows.length+' 条记录';
  document.getElementById('empty').hidden=n!==0;
}
function jump(){
  const dest=document.getElementById(location.hash.slice(1));
  if(dest && dest.hidden){
    search.value='';choice.value='';filter();dest.scrollIntoView();
  }
}
search.addEventListener('input', filter);
choice.addEventListener('change', filter);
window.addEventListener('hashchange',jump);
filter();jump();
"""


def esc(x):
    return html.escape(str(x),quote=True)


def refs(items, targets):
    return ' '.join(f'<a class="ref" href="#{targets[x]}">{esc(x)}</a>' for x in items)


def page(folder):
    def get(file):
        return json.loads((folder/file).read_text(encoding='utf-8'))
    source=get('sources.json')['sources']
    cards,anchors=catalogue(source)
    terms,pending=get('terms.json'),get('pending.json')
    delta=get('changes.json')
    rows=terms['terms']+pending['terms']
    table=indexed(rows,'term_id','记录')
    ev=indexed(get('evidence.json')['evidence'],'evidence_id','依据')
    class Context:
        q=anchors
        src=cards
        cfg={'subfield':rows[0]['subfield'] if rows else ''}
    library.validate(Context,table,ev)
    require(terms['library_version']==pending['library_version']==delta['library_version'],'版本不一致')
    version=esc(terms['library_version'])
    reverse=defaultdict(list)
    targets={tid:'term'+str(i) for i,tid in enumerate(table)}
    qtargets={qid:'quote'+str(i) for i,qid in enumerate(anchors)}
    parts=['<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; style-src &#39;unsafe-inline&#39;; script-src &#39;unsafe-inline&#39;; base-uri &#39;none&#39;; form-action &#39;none&#39;">',
           '<title>氮气吸附图表用语 · '+version+'</title><style>'+STYLE+'</style>',
           '<body><div class="wrap" id="top"><header><div class="eyebrow">N₂　/　图表校读　　'+version+'</div>',
           '<h1>氮气吸附图表用语</h1>',
           f'<p>收录 {len(terms["terms"])} 项　·　待补证 {len(pending["terms"])} 项　·　{len(cards)} 个入口 / {len({x["work_id"] for x in source})} 部作品</p>',
           '<a href="#actions">审读与回执</a><a href="#sources">回查文献</a></header><main><aside>',
           '<label for="query">词形、别名或编号</label><input id="query" type="search" autocomplete="off">',
           '<select id="status" aria-label="收录状态"><option value="">全部记录</option><option value="collected">收录</option><option value="pending">待补证</option></select>',
           '<small id="count" aria-live="polite"></small><nav aria-label="词库">']
    for row in rows:
        key=targets[row['term_id']]
        is_open=row['status']=='pending'
        title=('待核 · ' if is_open else '')+row['zh']
        parts.append(f'<a class="{"openq" if is_open else ""}" href="#{key}" id="nav-{key}">{esc(title)}<span>{esc(row["en"])}</span></a>')
    parts.append('</nav></aside><div><p id="empty" hidden>未查到匹配的词形或编号。请缩短查询或切换到全部记录。</p>')
    for row in rows:
        tid=row['term_id']
        state=row['status']
        is_open=state=='pending'
        words=[tid,row['zh'],row['en']]+[a['form'] for a in row['aliases']]
        parts.append(f'<article id="{targets[tid]}" class="{"openq" if is_open else ""}" data-name="{esc(" ".join(words))}" data-state="{esc(state)}">')
        parts.extend([f'<p class="flag">{esc(tid)}　{"待补证 · 不作定译" if is_open else "整理者收录"}</p>',
                      f'<h2>{esc(row["zh"])}</h2><p class="english">{esc(row["en"])}</p>',
                      '<p>'+esc(row['definition'])+'</p><h3>使用边界</h3><p>'+esc(row['usage_boundary'])+'</p>'])
        if row['aliases']:
            parts.append('<h3>写法与限制</h3><ul>')
            for a in row['aliases']:
                parts.append('<li><b>'+esc(a['form'])+'</b>　'+esc(a['limit'])+' '+refs([a['via']],qtargets)+'</li>')
            parts.append('</ul>')
        if is_open:
            parts.append('<h3>所缺材料</h3><p>'+esc(row['need'])+'</p>')
        groups=defaultdict(list)
        for key in row['evidence_ids']:
            e=ev[key]
            groups[e['support_type'],e['concept_note']].append(e['excerpt_id'])
            reverse[e['excerpt_id']].append(tid)
        parts.append(f'<details><summary>审读依据 · {len(row["evidence_ids"])} 处关联</summary>')
        parts.append('<p>'+esc(row['status_reason'])+'</p><p>'+esc(row.get('rendering',''))+'</p>')
        for (role,note),ids in groups.items():
            label={'definition':'含义','term_usage':'用法与范围','bilingual_mapping':'双语对读'}[role]
            parts.append('<p><b>'+label+'</b>　'+esc(note)+' '+refs(ids,qtargets)+'</p>')
        parts.append('</details></article>')
    parts.append('<section id="actions"><h2>审读与回执</h2>')
    for r in delta.get('responses',[]):
        parts.append('<h3>'+esc(r['id']+'　'+r['outcome'])+'</h3><p>'+esc(r['note'])+'</p>'+refs(r.get('term_ids',[]),targets))
    for r in delta.get('reviews',[]):
        parts.append('<p>'+refs([r['term_id']],targets)+esc(r['decision']+'　'+r['finding'])+'</p>')
    for c in delta.get('changes',[]):
        if 'from_id' in c:
            parts.append('<h3>'+esc(c['from_id']+' → '+c['to_id'])+'</h3><p>'+esc(c['before'].get('text',''))+' → '+esc(c['after'].get('text',''))+'</p>')
    parts.append('</section><section id="sources"><h2>回查文献</h2><p>每段原文在此展示一次。背景由编者整理。链接以文字列出，页面不会访问原站。</p>')
    for sid,card in cards.items():
        parts.extend(['<h3>'+esc(sid+'　'+card['citation'])+'</h3>',
                      '<p class="note">'+esc(card['work_id']+'　'+card.get('rights_id',''))+'</p>',
                      '<code>'+esc(card['url'])+'</code><p>编者背景　'+esc(card.get('context_note',''))+'</p>'])
        for fragment in card['excerpts']:
            x=fragment['excerpt_id']
            parts.append(f'<div class="line" id="{qtargets[x]}"><span class="eyebrow">{esc(x)}　{esc(fragment["language"])}</span>')
            parts.append('<blockquote>'+esc(fragment['quote'])+'</blockquote><p class="note">'+esc(fragment['locator'])+'</p>')
            parts.append(refs(reverse[x],targets)+' <a class="back" href="#top">回到索引</a></div>')
    parts.append('</section></div></main></div><script>'+JS+'</script></body></html>')
    return '\n'.join(parts)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Export a local reading copy, no web server required')
    parser.add_argument('case',type=Path)
    parser.add_argument('destination',type=Path)
    args=parser.parse_args()
    target=args.destination.resolve()
    require(target.suffix.lower()=='.html' and not target.is_relative_to(ROOT) and not target.exists(),
            '请在作品包外选择未使用的 .html 文件名')
    text=page(args.case)
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('xb') as out:
        out.write(text.encode())
    print('Generated reading copy:',len(text.encode()),'bytes')
