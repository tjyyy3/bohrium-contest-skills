"""Read an offline case, resolve its evidence and suggest places to compare."""
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEVEN = ('terms.json', 'pending.json', 'sources.json', 'evidence.json',
         'changes.json', 'run-log.json', 'summary.md')
ROLES = {'term_usage', 'definition', 'bilingual_mapping'}
MODES = {'build', 'audit', 'maintain'}
STATES = {'missing', 'unread', 'access_failed', 'concept_mismatch'}


class Problem(ValueError):
    def __init__(self, why, status='invalid', item='input'):
        self.issue = {'status': status, 'object': item, 'reason': why}
        super().__init__(why)


def require(good, why, status='invalid', item='input'):
    if not good:
        raise Problem(why, status, item)


def data(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode()


def digest(b):
    return hashlib.sha256(b).hexdigest()


def clean_json(raw, item):
    def pairs(fields):
        obj = dict(fields)
        require(len(fields) == len(obj), '重复 JSON 键', 'invalid', item)
        return obj

    def bad_constant(_):
        raise Problem('非有限数字', 'invalid', item)

    try:
        parsed = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=pairs, parse_constant=bad_constant)
    except (UnicodeError, json.JSONDecodeError) as err:
        raise Problem('无法解析 UTF-8 JSON，检查编码与语法', 'access_failed', item) from err
    require(isinstance(parsed, dict), '须为 JSON 对象', 'invalid', item)
    return parsed


def local(base, rel, root):
    require(isinstance(rel, str) and rel and ':' not in rel and '\\' not in rel
            and not rel.startswith('/'), '只支持相对 POSIX 路径')
    p = (base / rel).resolve()
    require(p.is_relative_to(root.resolve()), '路径越过本次任务目录')
    return p


def read_bytes(path, item):
    try:
        return path.read_bytes()
    except FileNotFoundError as err:
        raise Problem('未提供该文件', 'missing', item) from err
    except OSError as err:
        raise Problem('本地文件无法读取', 'access_failed', item) from err


def indexed(rows, key, label):
    require(isinstance(rows, list), label + ' 必须是数组')
    result = {}
    for row in rows:
        require(isinstance(row, dict), label + ' 含非对象')
        tag = row.get(key)
        require(isinstance(tag, str) and tag.strip() and tag not in result,
                label + ' ID 缺失或重复', 'invalid', str(tag))
        result[tag] = row
    return result


def texts(obj, names, label):
    for key in names.split():
        value = obj.get(key)
        require(isinstance(value, str) and value.strip(), label + ' 缺少 ' + key)


def forms(s):
    return unicodedata.normalize('NFKC', s).casefold().strip()


def compact(s):
    return re.sub(r'[\s\-_‐‑‒–—−/·]', '', forms(s))


def identity(s):
    if s.get('doi'):
        return 'doi:' + re.sub('^https?://(dx[.])?doi[.]org/', '', forms(s['doi']))
    return forms(s.get('report_number') or s['work_id'])


def catalogue(rows):
    src = indexed(rows, 'source_id', '来源')
    quotations = {}
    work_to_id, id_to_work = {}, {}
    for name, card in src.items():
        texts(card, 'work_id citation url reading_scope', name)
        require(isinstance(card.get('language'), list) and card['language'], name + ' 缺语种')
        key, work = identity(card), card['work_id']
        require(work_to_id.setdefault(work, key) == key and id_to_work.setdefault(key, work) == work,
                '同一标识被拆分或错误合并，先核对版次和 DOI', 'invalid', name)
        require(card.get('excerpts'), '来源卡没有摘录', 'missing', name)
        for eid, q in indexed(card['excerpts'], 'excerpt_id', name).items():
            texts(q, 'quote locator language', eid)
            require(eid not in quotations and q['language'] in {'zh','en'}
                    and q['language'] in card['language'], '摘录编号重复或语种冲突', 'invalid', eid)
            quotations[eid] = (name, q)
    return src, quotations


class Case:
    """The task root contains cases/<id>/input.json. Never follow a source URL."""
    def __init__(self, entry):
        self.entry = Path(entry).resolve()
        self.here = self.entry.parent
        self.root = self.here.parent.parent
        self.cfg = clean_json(read_bytes(self.entry, 'input.json'), 'input.json')
        c = self.cfg
        texts(c, 'case_id mode domain subfield output_directory network_policy', '任务')
        self.cid, self.mode = c['case_id'], c['mode']
        require(self.mode in MODES and self.cid == self.here.name, '案号或工作模式不符')
        require(self.here.parent.name == 'cases', '入口须为 cases/<案号>/input.json')
        self.profile = c.get('run_profile', {})
        require(c['network_policy'] == 'offline_materials_only' and self.profile.get('network') is False,
                '仅支持明确禁网的输入')
        for k in ('max_agent_steps', 'max_wall_minutes'):
            require(type(self.profile.get(k)) is int and self.profile[k] >= 1, '缺少正整数上限 '+k)
        require(type(c.get('target_term_count')) is int and c['target_term_count'] > 0, '数量须为正整数')
        self.out = local(self.here, c['output_directory'], self.here)
        require(self.out != self.here, '需独立的输出目录')
        self.state = self.here / '.termwork'
        self.files = {'input.json': digest(read_bytes(self.entry, 'input.json'))}
        self.issues = []
        self.docs = {}
        self.prior = {}
        self.base_ids = []
        self.extra_ids = []
        self.src, self.q, self.old, self.old_ev = {}, {}, {}, {}

    def take(self, key):
        rel = self.cfg.get(key)
        try:
            if not rel:
                raise Problem('缺少引用', 'missing', key)
            path = local(self.here, rel, self.root)
            raw = read_bytes(path, rel)
            self.files[rel] = digest(raw)
            if path.suffix == '.json':
                return clean_json(raw, rel)
            return raw.decode('utf-8-sig')
        except Problem as err:
            self.issues.append(err.issue)
        except UnicodeError:
            self.issues.append(dict(object=key, status='access_failed', reason='文本编码错误'))
        return None

    def read(self):
        for k in ('instructions', 'output_requirements', 'brief'):
            self.docs[k] = self.take(k)
        rows = []
        keys = ['source_index']
        if self.mode == 'maintain':
            self.docs['change_requests'] = self.take('change_requests')
            if self.cfg.get('supplemental_source_index'):
                keys.append('supplemental_source_index')
        if self.mode == 'build':
            require(not any(self.cfg.get(key) for key in ('existing_library', 'evidence_file', 'change_requests',
                    'existing_pending','existing_sources','supplemental_source_index')), '建库输入混有旧表或增量材料')
        for k in keys:
            f = self.take(k)
            if f is None:
                continue
            s = indexed(f.get('sources'), 'source_id', k)
            if not s:
                self.issues.append(dict(object=k, status='missing', reason='空来源集'))
            (self.base_ids if k == 'source_index' else self.extra_ids).extend(s)
            rows.extend(s.values())
        self.src, self.q = catalogue(rows)
        if self.mode != 'build':
            for k in ('existing_library','existing_pending','existing_sources','evidence_file'):
                if k not in self.cfg and k in ('existing_pending','existing_sources'):
                    continue
                x = self.take(k)
                if x is not None:
                    self.prior[k] = x
            for k in ('existing_library','existing_pending'):
                if k not in self.prior:
                    continue
                for tid, t in indexed(self.prior[k].get('terms'), 'term_id', k).items():
                    require(tid not in self.old, '旧表有重号，两表必须能区分')
                    self.old[tid] = t
            self.old_ev = indexed(self.prior.get('evidence_file',{}).get('evidence',[]),'evidence_id','旧证据')
        self.stamp = digest(data(dict(sorted(self.files.items()))))
        return self

    def questions(self):
        if self.mode == 'build':
            b = self.docs['brief'] or {}
            return [r['id'] for r in b.get('topics',[])] + ([b['loose_note']['id']] if b.get('loose_note') else [])
        if self.mode == 'audit':
            return [r['id'] for r in self.cfg.get('review_questions',[])]
        return [r['request_id'] for r in (self.docs.get('change_requests') or {}).get('requests',[])]

    def works(self, ids):
        return sorted({self.src[i]['work_id'] for i in ids})


def candidates(case):
    """Repeated surface strings and same-work locator pairs. Never infer equivalence."""
    hits, paired = defaultdict(set), defaultdict(lambda: defaultdict(list))
    for eid,(sid,q) in case.q.items():
        lang, text, loc = q['language'], forms(q['quote']), forms(q['locator'])
        work = case.src[sid]['work_id']
        for pos, num in re.findall(r'(图|fig(?:ure)?\.?|表|table)\s*(\d+)', loc):
            anchor = ('图' if pos.startswith(('图','fig')) else '表') + num
            paired[work, anchor][lang].append(eid)
        if '摘要' in loc or 'abstract' in loc:
            paired[work, '摘要'][lang].append(eid)
        chunks = re.findall('[\u3400-\u9fff]+', text) if lang == 'zh' else [re.findall(r'[a-z]+[0-9]*', text)]
        for chunk in chunks:
            for length in range(2, min(6, len(chunk))+1):
                for start in range(len(chunk)-length+1):
                    piece = ('' if lang=='zh' else ' ').join(chunk[start:start+length])
                    hits[piece].add(eid)
    rows = []
    for token, ids in sorted(hits.items(), key=lambda kv:(-len(kv[0]),kv[0])):
        works = case.works(case.q[x][0] for x in ids)
        if len(works) < 2 or any(token in prev['text'] and sorted(ids)==prev['refs'] for prev in rows):
            continue
        rows.append(dict(text=token, refs=sorted(ids), works=len(works)))
    return {'repeated':sorted(rows, key=lambda x:(-x['works'],-len(x['text']),x['text']))[:24],
            'co_located':[dict(work=w, location=loc, **d) for (w,loc),d in paired.items() if len(d)==2],
            'notice':'同位置与重复字符串仅用于定位。检查原句、分支、量纲和图号后再作判断。'}
