"""Verify a projected result against a particular original case, without rewriting it."""
import argparse
import json
import re
import sys
from pathlib import Path
from sources import load, name, items
from matrix import specs

def required(contract):
    if isinstance(contract,list):
        return [name(x) for x in contract if isinstance(name(x),str)]
    if not isinstance(contract,dict):
        return []
    keys=[]
    for k in ('result_json_fields','required_fields','required_keys','required','fields','output_fields','result_fields','properties'):
        if k=='properties' and isinstance(contract.get('required'),list):
            continue
        keys.extend(name(x) for x in specs(contract.get(k)) if x.get('required') is not False)
    for k in ('result.json','result_json','schema','json_schema','result_json_schema'):
        if k in contract:
            keys.extend(required(contract[k]))
    return list(dict.fromkeys(x for x in keys if isinstance(x,str)))

def check_contract(contract,actual,full=False):
    problems,notes=[],[]
    keys=required(contract)
    if not isinstance(actual,dict):
        return ['result is not an object'],notes
    permitted=set()
    if isinstance(contract,dict):
        permitted.update(items(contract.get('allow_empty_fields')))
        for k in ('result_json_fields','required_fields','fields','output_fields'):
            permitted.update(name(x) for x in specs(contract.get(k)) if x.get('allow_empty') is True)
    for key in keys:
        if key not in actual or actual[key] is None or isinstance(actual[key],str) and not actual[key].strip():
            problems.append('absent or blank: '+key)
        elif actual[key] in ([],{}) and key not in permitted:
            notes.append('check empty field with case: '+key)
    if full and isinstance(contract,dict):
        obj=contract
        for k in ('result.json','result_json','schema','json_schema','result_json_schema'):
            if isinstance(obj.get(k),dict):
                obj=obj[k]
        if 'properties' in obj and ('type' in obj or '$schema' in obj):
            schema_text=json.dumps(obj)
            if re.search(r'"\$ref"\s*:\s*"(?!#)',schema_text):
                notes.append('review schema references manually; offline check')
            else:
                try:
                    from jsonschema import validators
                except ImportError:
                    notes.append('install jsonschema for full schema check; checked top level only')
                else:
                    cls=validators.validator_for(obj)
                    cls.check_schema(obj)
                    problems.extend('schema '+e.json_path+': '+e.message[:180] for e in cls(obj).iter_errors(actual))
                    notes.append('checked JSON Schema')
        elif obj:
            notes.append('checked declared top-level keys; inspect prose and types manually')
    if contract and not keys:
        notes.append('unparsed contract: inspect original clauses')
    return list(dict.fromkeys(problems)),list(dict.fromkeys(notes))

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input',required=True,type=Path)
    ap.add_argument('--result',required=True,type=Path)
    a=ap.parse_args()
    case=load(a.input/'case.json')
    order=load(a.input/'comparison-workorder.json')
    actual=load(a.result)
    errors,notes=[],[]
    if 'case_id' not in case or actual.get('case_id')!=case['case_id']:
        errors.append('case_id missing or changed')
    for obj in (case,order):
        problems,observations=check_contract(obj.get('output_contract',{}),actual,True)
        errors.extend(problems)
        notes.extend(observations)
    print(json.dumps({'errors':errors,'notes':notes},ensure_ascii=False))
    return 2 if errors else 0

if __name__=='__main__':
    sys.exit(main())
