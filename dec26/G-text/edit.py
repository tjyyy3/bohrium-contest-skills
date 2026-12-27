"""Local composition in source coordinates. Verification publishes result.json."""
import sys
sys.dont_write_bytecode = True
import re
from pathlib import Path
from PIL import Image, ImageChops, ImageColor, ImageDraw
from caseio import inputs, require, write, digest
from typefit import Fonts, content, fit, default_fonts


def rect(box, size, scale=1):
    require(len(box) == 4 and all(type(v) is int for v in box), 'integer xywh required')
    x, y, w, h = box
    require(min(x,y) >= 0 and min(w,h) > 0 and x+w <= size[0] and y+h <= size[1],
            'box outside canvas')
    return tuple(v * scale for v in (x,y,x+w,y+h))


def touches(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def validate(plan, size, vector=False):
    rows = plan['labels']
    require(isinstance(rows, list) and rows, 'no targets')
    ids, regions = set(), []
    protected = [rect(b, size) for b in plan.get('protect', [])]
    for row in rows:
        key = row['id']
        require(isinstance(key, str) and key.strip() and key not in ids, 'bad/duplicate id')
        ids.add(key)
        require(isinstance(row['old'], str) and row['old'].strip(), 'missing original label')
        require(re.fullmatch('#[0-9a-fA-F]{6}', row.get('ink','#111111')), 'ink must be #rrggbb')
        for field in ('delete','markup'):
            require(type(row.get(field, False)) is bool, 'boolean ' + field)
        angle = row.get('rotate', 0)
        require(type(angle) is int and angle in (0, 90, 180, 270), 'clockwise quarter turns only')
        require(not row.get('delete') or not angle, 'no rotation on deletion')
        area = [rect(row['box'], size)]
        if not vector:
            area.append(rect(row['erase'], size))
        for box in area:
            require(not any(touches(box, b) for b in protected + regions), 'collision ' + key)
        regions.extend(area)


def base_image(source, scale):
    with Image.open(source) as im:
        require(im.format == 'PNG' and im.mode in ('P','L','LA','RGB','RGBA')
                and not getattr(im,'is_animated',False), 'need static 8-bit PNG')
        image = im.convert('RGBA')
    if scale != 1:
        return image.resize(tuple(v*scale for v in image.size), Image.Resampling.LANCZOS)
    return image


def plain_ink(crop, bg, key):
    # For a single ink antialiased on flat paper, the RGBA samples should
    # follow one line from the paper to the darkest coverage of that ink.
    colors = crop.getcolors(4096)
    require(colors, 'complex erase interior, use a mask ' + key)
    diffs = [tuple(c-b for c,b in zip(color,bg)) for count,color in colors]
    tip = max(diffs, key=lambda d: sum(x*x for x in d))
    length2 = sum(x*x for x in tip)
    require(length2, 'empty erase region ' + key)
    for delta in diffs:
        amount = max(0, sum(x*y for x,y in zip(tip,delta))/length2)
        require(all(abs(y-amount*x) <= 12 for x,y in zip(tip,delta)),
                'mixed colors inside erase, inspect and mask ' + key)

    # A distant long rule may share the ink color. Never try to classify
    # adjacent or touching objects as text from their pixels alone.
    delta = ImageChops.difference(crop, Image.new('RGBA',crop.size,bg))
    r,g,b,a = delta.split()
    ink = ImageChops.lighter(ImageChops.lighter(r,g),ImageChops.lighter(b,a))
    for axis,projection in enumerate(ink.getprojection()):
        occupied = list(re.finditer(b'\x01+', bytes(projection)))
        runs = []
        for m in occupied:
            start,end = m.span()
            box = (start,0,end,crop.height) if axis==0 else (0,start,crop.width,end)
            bounds = ink.crop(box).getbbox()
            span = bounds[3-axis]-bounds[1-axis]
            runs.append((start,end,span))
        for first,second in zip(runs,runs[1:]):
            gap = second[0]-first[1]
            for (start,end,span),neighbor in ((first,second),(second,first)):
                if span >= max(24,8*(end-start)):
                    require(gap*2 < span and span < 3*neighbor[2],
                            'isolated line inside erase, tighten or mask ' + key)


def luminance(rgb):
    def linear(c):
        s = c/255
        return s/12.92 if s <= 0.04045 else ((s+0.055)/1.055)**2.4
    return sum(linear(c)*k for c,k in zip(rgb,(.2126,.7152,.0722)))


def quarter_turn(tile, angle):
    if not angle:
        return tile
    return tile.transpose({90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
                           270: Image.Transpose.ROTATE_90}[angle])


def background(image, area, row):
    crop = image.crop(area)
    w,h = crop.size
    require(min(w,h) >= 3, 'erase area too small')
    bg = ImageColor.getcolor(row['bg'], 'RGBA') if 'bg' in row else crop.getpixel((0,0))
    for strip in ((0,0,w,1),(0,h-1,w,h),(0,0,1,h),(w-1,0,w,h)):
        require(all(lo == hi == v for (lo,hi),v in zip(crop.crop(strip).getextrema(), bg)),
                'nonuniform erase edge or clipped old text ' + row['id'])
    plain_ink(crop, bg, row['id'])
    image.paste(bg, area)
    return list(bg)


def restore(image, area, row):
    if 'patch' not in row:
        require('mask' not in row, 'mask requires patch')
        return dict(fill=background(image, area, row))
    require('bg' not in row, 'choose fill or patch')
    with Image.open(row['patch']) as patch, Image.open(row['mask']) as mask:
        require(mask.mode == 'L' and mask.size == patch.size == image.size and
                not sum(mask.histogram()[1:255]), 'need aligned binary L mask and clean plate')
        bounds = mask.getbbox()
        require(bounds and all(bounds[i] >= area[i] for i in (0,1)) and
                all(bounds[i] <= area[i] for i in (2,3)), 'mask outside erase')
        delta = ImageChops.difference(image, patch.convert('RGBA'))
        require(any(ImageChops.multiply(band, mask).getbbox() for band in delta.split()), 'empty patch')
        image.paste(patch.convert('RGBA'), (0,0), mask)
    return dict(patch_sha256=digest(row['patch']), mask_sha256=digest(row['mask']))


def prepare(plan, original_size, scale, fonts, vector=False):
    validate(plan, original_size, vector)
    labels = []
    for row in plan['labels']:
        blocks = content(row, plan['language'])
        size, lines = fit(row, blocks, fonts, scale) if blocks else (0, [])
        labels.append(dict(id=row['id'], old=row['old'], box=row['box'],
                           **{k:row[k] for k in ('term','object','evidence') if k in row},
                           action='replace' if blocks else 'delete', expected=blocks, rotate=row.get('rotate', 0),
                           rendered=[''.join(r['text'] for r in line['runs']) for line in lines],
                           ink=row.get('ink','#111111'), font_px=size, lines=lines))
    return labels


def compose(image, original_size, scale, plan, fonts, labels):
    for row, record in zip(plan['labels'], labels):
        area = rect(row['erase'], original_size, scale)
        record['erase'] = row['erase']
        require(scale == 1 or 'patch' not in row, 'use native scale for patch')
        record.update(restore(image, area, row))
        if not record['lines']:
            continue
        box = rect(row['box'], original_size, scale)
        tile = image.crop(box)
        if 'fill' in record:
            bg = tuple(record['fill'])
            require(all(lo == hi == v for (lo,hi),v in zip(tile.getextrema(), bg)),
                    'layout overlaps remaining graphics ' + row['id'])
            if bg[3] == 255:
                rgb = ImageColor.getrgb(record['ink'])
                lo,hi = sorted((luminance(rgb), luminance(bg)))
                ratio = (hi+.05)/(lo+.05)
                require(ratio >= 3, 'low contrast ' + row['id'])
                record['contrast_ratio'] = round(ratio, 3)
        angle = record['rotate']
        layer = Image.new('L', tile.size[::-1] if angle in (90, 270) else tile.size)
        draw = ImageDraw.Draw(layer)
        for line in record['lines']:
            for run in line['runs']:
                draw.text((run['x']-box[0], line['y']-box[1]), run['text'], anchor='ls', fill=255,
                          font=fonts.font(run['font'], record['font_px']))
        layer = quarter_turn(layer, angle)
        bounds = layer.getbbox()
        require(bounds and bounds[0] > 0 and bounds[1] > 0
                and bounds[2] < tile.width and bounds[3] < tile.height, 'clipped glyphs')
        record['ink_bounds_xyxy'] = [v+box[i%2] for i,v in enumerate(bounds)]
        image.paste(ImageColor.getcolor(record['ink'],'RGBA'), box, layer)


def edit(casefile, planfile, out):
    result, plan, source, (figure, check, metadata) = inputs(casefile, planfile, out)
    require(not metadata.exists(), 'choose fresh output directory for revision')
    scale, dpi = plan.get('scale',1), plan.get('dpi',300)
    require(type(scale) is int and 1 <= scale <= 4 and type(dpi) is int
            and 72 <= dpi <= 2400, 'bad scale/dpi')
    fonts = Fonts(plan['fonts'] if 'fonts' in plan else default_fonts())
    figure.parent.mkdir(parents=True, exist_ok=True)
    vector = figure.suffix.lower() == '.svg'
    if vector:
        from vector import parse, generate
        require(scale == 1 and source.suffix.lower() == '.svg', 'need native SVG')
        doc, size = parse(source)
        labels = prepare(plan, size, scale, fonts, True)
        generate(doc, figure, fonts, labels, plan)
    else:
        with Image.open(source) as im:
            size = im.size
        labels = prepare(plan, size, scale, fonts)
        image = base_image(source, scale)
        compose(image, size, scale, plan, fonts, labels)
        image.save(figure, dpi=(dpi,dpi), compress_level=6)
    report = dict(case_id=result['case_id'], language=plan['language'], source_sha256=digest(source),
                  plan_sha256=digest(planfile), figure_sha256=digest(figure), source_size=list(size),
                  scale=scale, fonts=fonts.info, labels=labels, protected=plan.get('protect', []),
                  limitations=plan.get('limitations', []))
    if 'term_check' in plan:
        report['term_check'] = plan['term_check']
    write(check, report)
    print('Rendered', len(labels), 'targets. Run verify.py before delivery.')


if __name__ == '__main__':
    edit(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
