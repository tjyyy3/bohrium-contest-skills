"""Read artifacts independently. Rebuild actual ink from the recorded baselines."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageColor
from caseio import inputs, read, write, digest, require
from edit import rect, validate, base_image
from typefit import content, Fonts, default_fonts, layout_box, cuts


def proof(row, rec, scale, fonts, lang):
    blocks = content(row, lang)
    require((rec['id'],rec['old'],rec['box'],rec['expected'],rec['ink']) ==
            (row['id'],row['old'],row['box'],blocks,row.get('ink','#111111')), 'label mismatch')
    require(rec['action'] == ('replace' if blocks else 'delete'), 'wrong action')
    require(all(rec.get(k) == row.get(k) for k in ('term','object','evidence')), 'source mismatch')
    require(rec['rotate'] == row.get('rotate', 0), 'rotation mismatch')
    lines = rec['lines']
    require(rec['rendered'] == [''.join(r['text'] for r in line['runs']) for line in lines],
            'rendered mismatch')
    expected = [(i,j,s) for i,b in enumerate(blocks) for j,s in enumerate(b['value'].split('\n'))]
    actual = []
    for line, visible in zip(lines, rec['rendered']):
        k = line['block'], line['paragraph']
        if not actual or actual[-1][:2] != k:
            actual.append((*k,''))
        require(visible and visible == line['raw'].rstrip(' '), 'missing text')
        actual[-1] = (*k, actual[-1][2] + line['raw'])
        paragraph = blocks[k[0]]['value'].split('\n')[k[1]]
        require(len(actual[-1][2]) in cuts(paragraph,row.get('unbreakable',[])), 'broken phrase')
        require([[r['font'],r['text']] for r in line['runs']] == fonts.chunks(visible), 'font coverage')
    require(actual == expected, 'text or sequence mismatch')
    if not blocks:
        require(rec['font_px'] == 0, 'deletion has ink')
        return
    size = rec['font_px']
    require(row.get('min',12)*scale <= size <= row['max']*scale, 'font size')
    x,y,w,h = (i*scale for i in layout_box(row))
    last = y
    for line in lines:
        cursor = None
        bottom = last
        for run in line['runs']:
            n, text, start = run['font'], run['text'], run['x']
            font = fonts.font(n, size)
            l,t,r,b = font.getbbox(text, anchor='ls')
            require(cursor in (None,start) and start+l > x and start+r < x+w
                    and line['y']+t > last and line['y']+b < y+h, 'clipping or overlap')
            bottom = max(bottom, line['y']+b)
            cursor = start + round(font.getlength(text))
        last = bottom


def changed(a,b):
    return ImageChops.difference(a,b).getbbox(alpha_only=False)


def verify_png(figure, source, plan, report, fonts):
    scale = report['scale']
    original = base_image(source,scale)
    size = report['source_size']
    require(original.size == tuple(i*scale for i in size), 'source size')
    with Image.open(figure) as png:
        require(png.format == 'PNG' and png.size == original.size and png.mode == 'RGBA'
                and not png.is_animated, 'image format')
        require(all(abs(d-plan.get('dpi',300)) < .1 for d in png.info['dpi']), 'density')
        actual = png.copy()
    rebuilt = original.copy()
    outside = actual.copy()
    for row, rec in zip(plan['labels'],report['labels']):
        area = rect(row['erase'],size,scale)
        box = rect(row['box'],size,scale)
        require(rec['erase'] == row['erase'], 'erase mismatch')
        outside.paste(original.crop(area), area)
        if 'patch' in row:
            require(scale == 1 and digest(row['patch']) == rec['patch_sha256']
                    and digest(row['mask']) == rec['mask_sha256'], 'patch drift')
            with Image.open(row['patch']) as clean, Image.open(row['mask']) as mask:
                require(mask.size == clean.size == original.size and mask.mode == 'L'
                        and not sum(mask.histogram()[1:255]), 'invalid mask')
                m = mask.copy()
                m.paste(0,area)
                require(not m.getbbox(), 'mask spills')
                rebuilt.paste(clean.convert('RGBA'),(0,0),mask)
        else:
            bg = tuple(rec['fill'])
            crop = original.crop(area)
            require(bg == crop.getpixel((0,0)), 'fill mismatch')
            rebuilt.paste(bg,area)
        require(changed(original.crop(area),rebuilt.crop(area)), 'no erasure')
        if rec['lines']:
            outside.paste(original.crop(box),box)
            _,_,w,h = layout_box(row)
            ink = Image.new('L', (w*scale,h*scale))
            pen = ImageDraw.Draw(ink)
            for line in rec['lines']:
                for run in line['runs']:
                    xy = run['x']-box[0], line['y']-box[1]
                    pen.text(xy,run['text'],font=fonts.font(run['font'],rec['font_px']),
                             fill=255,anchor='ls')
            if rec['rotate']:
                ink = ink.rotate(-rec['rotate'], expand=True)
            bounds = ink.getbbox()
            require(bounds and [v+box[i%2] for i,v in enumerate(bounds)] == rec['ink_bounds_xyxy'],
                    'ink bounds')
            blank = rebuilt.crop(box)
            rebuilt.paste(ImageColor.getcolor(rec['ink'],'RGBA'),box,ink)
            require(changed(blank,rebuilt.crop(box)), 'invisible ink')
    require(not changed(outside,original), 'non-target pixels changed')
    require(not changed(rebuilt,actual), 'pixels differ from verified text and repairs')
    return 'RGBA replay and outside-region pixel equality'


def verify(casefile, planfile, out):
    result, plan, source, (figure, check, metadata) = inputs(casefile, planfile, out)
    report = read(check)
    require(report['case_id'] == result['case_id'] and report['language'] == plan['language']
            and report['scale'] == plan.get('scale',1) and report['protected'] == plan.get('protect',[])
            and report['limitations'] == plan.get('limitations',[]), 'case metadata mismatch')
    for field, path in [('figure',figure),('plan',planfile),('source',source)]:
        require(report[field+'_sha256'] == digest(path), field+' digest mismatch')
    require(report.get('term_check') == plan.get('term_check'), 'term check mismatch')
    vector = figure.suffix.lower() == '.svg'
    validate(plan,report['source_size'],vector)
    fonts = Fonts(plan['fonts'] if 'fonts' in plan else default_fonts())
    require(report['fonts'] == fonts.info, 'font drift')
    require(len(report['labels']) == len(plan['labels']), 'target count')
    for row,rec in zip(plan['labels'],report['labels']):
        proof(row,rec,report['scale'],fonts,plan['language'])
    if vector:
        from vector import verify_svg
        method = verify_svg(source,figure,report,plan)
    else:
        method = verify_png(figure,source,plan,report,fonts)
    checks = dict(target_count=len(report['labels']), method=method,
                  text_matches_plan=True, bytecode_disabled=sys.dont_write_bytecode,
                  scope='Programmatic checks only. Source interpretation and visual review are separate.')
    if metadata.exists():
        require(read(metadata) == result and report['verification'] == checks, 'result drift')
    else:
        report['verification'] = checks
        write(check,report)
        write(metadata,result)
    print(result['case_id'], checks)


if __name__ == '__main__':
    verify(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
