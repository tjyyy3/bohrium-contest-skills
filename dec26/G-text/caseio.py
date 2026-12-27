"""Read Harbor inputs and pin output names. Inspection needs only Python."""
import sys
sys.dont_write_bytecode = True
import hashlib
import json
import re
from pathlib import Path, PurePosixPath


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), 'duplicate JSON key')
    return obj


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=unique)


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode())


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def local(root, name):
    require(isinstance(name, str) and name and not re.search(r'[:\\\x00]', name), 'bad path')
    require(all(part not in ('', '.', '..') for part in name.split('/')), 'unsafe path')
    path = root.joinpath(name)
    require(path.resolve().is_relative_to(root.resolve()), 'path escapes root')
    return path


def inventory(casefile):
    casefile = Path(casefile)
    case = read(casefile)
    cid = case['case_id']
    require(isinstance(cid, str) and cid.strip(), 'bad case_id')
    contract = case['output_contract']
    result = {'case_id': cid}
    for key, schema in contract.items():
        if key not in ('figure', 'labels_check'):
            require(key != 'case_id' and schema.get('required') is False,
                    'unhandled required field ' + key)
            continue
        require(schema['type'] == 'path', 'expected path field')
        name = schema['value']
        path = local(Path('.'), name)
        require(path.suffix.lower() in (('.png', '.svg') if key == 'figure' else ('.json',)),
                'unsupported artifact type')
        result[key] = name
    require('figure' in result and 'labels_check' in result, 'incomplete contract')
    require(result['labels_check'].lower() != 'result.json', 'reserved result name')
    files = {}
    for row in case['input_files']:
        name = str(PurePosixPath(row['path']).relative_to('/input'))
        require(name not in files, 'duplicate input path')
        path = local(casefile.parent, name)
        files[name] = ('missing' if not path.is_file() else
                       'ok' if path.stat().st_size == row['bytes'] and digest(path) == row['sha256']
                       else 'mismatch')
    require(str(PurePosixPath(case['task_file']).relative_to('/input')) in files,
            'task file absent from manifest')
    return result, files


def bind_terms(plan, root, files):
    """Join only by the explicit case key, never approximate-match a label."""
    spec = plan.get('glossary')
    if spec is None:
        require(not any('term' in row for row in plan['labels']), 'term needs glossary')
        return
    name = spec['file']
    require(name in files, 'unlisted glossary')
    table = read(local(root, name))
    for field in spec.get('rows', []):
        table = table[field]
    if isinstance(table, list):
        pairs = [(entry[spec['key']], entry) for entry in table]
    else:
        require(isinstance(table, dict), 'need glossary list or object')
        pairs = list(table.items())
    mapping = spec['fields']
    require(mapping and set(mapping) <= {'old','zh','en','text','neutral'}, 'invalid glossary fields')
    entries = {}
    for key, entry in pairs:
        require(isinstance(key, str) and key.strip() and key not in entries, 'bad or duplicate term id')
        entries[key] = entry
    used = set()
    for row in plan['labels']:
        if 'term' not in row:
            continue
        key = row['term']
        require(key in entries, 'unknown term ' + str(key))
        entry = entries[key]
        for field, column in mapping.items():
            value = key if column == '@key' else entry if column == '@value' else entry[column]
            require(isinstance(value, str) and value.strip(), 'empty term ' + key)
            require(row.get(field, value) == value, 'conflicting ' + field + ' in ' + key)
            row[field] = value
        used.add(key)
    require(used, 'no term references')
    unused = sorted(set(entries)-used)
    require(not spec.get('require_all', False) or not unused, 'unused terms ' + str(unused))
    plan['term_check'] = {'file':name, 'used':sorted(used), 'unused':unused}


def inputs(casefile, planfile, out):
    result, files = inventory(casefile)
    require(all(v == 'ok' for v in files.values()), 'input check failed ' + str(files))
    plan = read(planfile)
    require(plan['case_id'] == result['case_id'], 'case mix-up')
    require(plan['source'] in files, 'unlisted source')
    require('term_check' not in plan, 'reserved term_check field')
    bind_terms(plan, Path(casefile).parent, files)
    source = local(Path(casefile).parent, plan['source'])
    paths = [local(out, result[k]) for k in ('figure', 'labels_check')] + [local(out, 'result.json')]
    require(not out.resolve().is_relative_to(Path(casefile).resolve().parent), 'output inside input')
    require(len(set(x.resolve() for x in paths)) == 3, 'artifact collision')
    return result, plan, source, paths


if __name__ == '__main__':
    result, files = inventory(sys.argv[1])
    print(json.dumps(dict(contract=result, inputs=files, bytecode_disabled=sys.dont_write_bytecode),
                     ensure_ascii=False, indent=2))
    sys.exit(0 if all(v == 'ok' for v in files.values()) else 2)
