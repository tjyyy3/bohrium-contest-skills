"""Audit an already rendered, registered PNG against a separate transcription."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
from shutil import copyfile
from PIL import Image, ImageChops
from caseio import inputs, read, write, digest, require
from edit import base_image, rect, validate
from typefit import content


def compare(casefile, planfile, candidate, readback, out):
    result,plan,source,(figure,check,metadata) = inputs(casefile,planfile,out)
    require(not any(p.exists() for p in (figure,check,metadata)), 'choose a fresh output')
    require(figure.suffix.lower()=='.png' and plan.get('scale',1)==1, 'native PNG only')
    original = base_image(source,1)
    image = base_image(candidate,1)
    require(original.size==image.size, 'unregistered canvas')
    size = original.size
    validate(plan,size)
    evidence = read(readback)
    require(evidence['case_id']==result['case_id'] and evidence['figure_sha256']==digest(candidate),
            'readback does not identify this candidate')
    require(isinstance(evidence['source'],str) and evidence['source'].strip(), 'record actual source')
    observations = evidence['labels']
    require(len(observations)==len(plan['labels']), 'readback count')
    diff = ImageChops.difference(original,image)
    records = []
    for row,obs in zip(plan['labels'],observations):
        key = row['id']
        blocks = content(row,plan['language'])
        require(key==obs['id'] and obs['values']==[b['value'] for b in blocks],
                'readback mismatch ' + key)
        require(isinstance(obs['review'],str) and obs['review'].strip(), 'missing visual review ' + key)
        erase = rect(row['erase'],size)
        box = rect(row['box'],size)
        require(diff.crop(erase).getbbox(alpha_only=False), 'old area unchanged ' + key)
        if blocks:
            require(diff.crop(box).getbbox(alpha_only=False), 'layout area unchanged ' + key)
            diff.paste((0,0,0,0),box)
        diff.paste((0,0,0,0),erase)
        records.append(dict(id=key,old=row['old'],action='replace' if blocks else 'delete',
                            expected=blocks,readback=obs['values'],review=obs['review'],
                            erase=row['erase'],box=row['box']))
    require(not diff.getbbox(alpha_only=False),'changes outside authorized regions')
    report = dict(case_id=result['case_id'],language=plan['language'],labels=records,
                  source_sha256=digest(source),plan_sha256=digest(planfile),
                  figure_sha256=digest(candidate),candidate_source=evidence['source'],
                  limitations=plan.get('limitations',[]),
                  verification='Compared supplied transcription and native RGBA regions. '
                               'No OCR, model execution or visual inspection by this script.')
    if 'term_check' in plan:
        report['term_check'] = plan['term_check']
    figure.parent.mkdir(parents=True,exist_ok=True)
    copyfile(candidate,figure)
    require(digest(figure)==report['figure_sha256'],'copy mismatch')
    write(check,report)
    write(metadata,result)
    print('Candidate preserved byte for byte. Review the supplied observations before delivery.')


if __name__ == '__main__':
    compare(*map(Path,sys.argv[1:]))
