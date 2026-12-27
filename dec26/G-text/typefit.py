"""Opt-in scientific spans, exact language selection and measured typesetting."""
import sys
sys.dont_write_bytecode = True
import re
import hashlib
import unicodedata
from io import BytesIO
from functools import lru_cache
from pathlib import Path
from PIL import ImageFont
from caseio import require

SUB = str.maketrans('0123456789+-()', '₀₁₂₃₄₅₆₇₈₉₊₋₍₎')
SUP = str.maketrans('0123456789+-−()', '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁽⁾')
GREEK = dict(zip('alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega'.split(),
                 'αβγδεζηθικλμνξοπρστυφχψω'))
HAN = r'\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af'


def scientific(kind, token):
    if kind == 'greek':
        require(token.lower() in GREEK and token in (token.lower(), token.capitalize()), token)
        letter = GREEK[token.lower()]
        return letter.upper() if token[0].isupper() else letter
    if kind in ('sub', 'sup'):
        require(re.fullmatch(r'[0-9()+-]+', token), token)
        return token.translate(SUB if kind == 'sub' else SUP)
    if kind == 'unit':
        match = re.fullmatch(r'([a-zA-ZµμΩÅ°]+)\^?([+−-]?[0-9]+)', token)
        require(match, token)
        return match[1] + match[2].translate(SUP)
    require(kind == 'chem', 'unknown span ' + kind)
    match = re.fullmatch(r'([A-Za-z0-9()\[\]]+?)(?:\^([0-9]*[+-])|([+-]))?', token)
    require(match, 'use explicit charge e.g. SO4^2-')
    body, charge, sign = match.groups()
    if sign and re.fullmatch(r'[A-Z][a-z]?[0-9]+', body):
        raise ValueError('ambiguous charge: use explicit ^ e.g. O2^+ or Fe^3+')
    require(re.fullmatch(r'(?:[A-Z][a-z]?|[()\[\]])(?:[A-Z][a-z]?|[0-9()\[\]])*', body), body)
    return re.sub('[0-9]+', lambda m: m[0].translate(SUB), body) + (charge or sign or '').translate(SUP)


def content(row, lang):
    require(lang in ('zh', 'en', 'bilingual', 'keep'), 'language')
    keys = set(row).intersection({'text', 'zh', 'en', 'neutral'})
    require(row.get('direction', 'ltr') == 'ltr', 'unsupported text direction')
    if row.get('delete') is True:
        require(not keys, 'deletion cannot have text')
        return []
    if 'neutral' in keys:
        require(len(keys) == 1, 'ambiguous neutral')
        order = ['neutral']
    elif lang == 'keep':
        require(keys == {'text'}, 'keep requires literal text')
        order = ['text']
    else:
        require(keys <= {'zh', 'en'}, 'language-specific text required')
        order = row.get('order', ['zh', 'en']) if lang == 'bilingual' else [lang]
        require(lang != 'bilingual' or order in (['zh','en'], ['en','zh']), 'bilingual order')
    blocks = []
    for key in order:
        s = row.get(key)
        require(isinstance(s, str) and all(x.strip() for x in s.split('\n'))
                and not re.search(r'[\x00-\x09\x0b-\x1f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]', s), 'invalid ' + key)
        if row.get('markup'):
            s = re.sub(r'\[\[([a-z]+):(.+?)\]\]', lambda m: scientific(m[1], m[2]), s)
            require('[[' not in s and ']]' not in s, 'broken span')
        require(not any(unicodedata.bidirectional(c) in ('R', 'AL', 'AN')
                        or unicodedata.category(c) in ('Mn', 'Mc', 'Me', 'Cf') for c in s),
                'requires a shaping or bidi renderer, review exact spelling for ' + key)
        if key == 'en':
            require(not re.search('[' + HAN + ']', s), 'Han character in English')
        blocks.append({'language': key, 'value': s})
    return blocks


def default_fonts():
    bases = [Path('/usr/share/fonts'), Path('/usr/local/share/fonts'), Path('C:/Windows/Fonts')]
    names = ['DejaVuSans.ttf', 'LiberationSans-Regular.ttf', 'arial.ttf',
             'NotoSansCJK-Regular.ttc', 'NotoSansSC-Regular.otf', 'NotoSansSC-VF.ttf',
             'SourceHanSansSC-Regular.otf', 'wqy-zenhei.ttc', 'msyh.ttc', 'seguisym.ttf', 'simsun.ttc']
    paths = sorted(p for root in bases if root.exists() for p in root.rglob('*') if p.name in names)
    return [[str(p),2] if name == 'NotoSansCJK-Regular.ttc' else str(p)
            for name in names for p in paths if p.name == name]


@lru_cache(maxsize=12)
def font_data(path, mtime, length):
    data = Path(path).read_bytes()
    return data, hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=64)
def face(path, index, size, data):
    f = ImageFont.truetype(BytesIO(data), size, index, layout_engine=ImageFont.Layout.BASIC)
    if 'NotoSansSC-VF' in path:
        f.set_variation_by_axes([400])
    return f


@lru_cache(maxsize=24)
def coverage(data, index):
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return None
    with TTFont(BytesIO(data), fontNumber=index, lazy=True) as tt:
        return frozenset(tt.getBestCmap())


class Fonts:
    def __init__(self, paths):
        self.info = []
        self.maps = []
        self.data = []
        for item in paths:
            path, index = (item, 0) if isinstance(item, str) else item
            require(Path(path).is_file(), 'font missing ' + path)
            stat = Path(path).stat()
            data, sha = font_data(path, stat.st_mtime_ns, stat.st_size)
            self.data.append(data)
            font = face(path, index, 40, data)
            self.info.append(dict(path=path, index=index, family=font.getname()[0], sha256=sha))
            self.maps.append(coverage(data, index))
        require(self.info, 'provide local fonts')

    def font(self, n, size):
        return face(self.info[n]['path'], self.info[n]['index'], size, self.data[n])

    @lru_cache(maxsize=4096)
    def supports(self, i, char):
        if self.maps[i] is not None:
            return ord(char) in self.maps[i]
        f = self.font(i, 40)
        mask = bytes(f.getmask(char))
        return char.isspace() or (any(mask) and mask != bytes(f.getmask('\U0010ffff')))

    @lru_cache(maxsize=4096)
    def choose(self, char):
        for i in range(len(self.maps)):
            if self.supports(i, char):
                return i
        raise ValueError('missing glyph U+%04X' % ord(char))

    def chunks(self, s):
        # Prefer one face across the signs and digits of each script run.
        chunks = []
        for token in re.findall(r'[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁽⁾]+|[₀-₉₊₋₍₎]+|.', s):
            n = self.choose(token[0])
            if len(token) > 1:
                shared = [i for i in range(len(self.maps))
                          if all(self.supports(i,c) for c in token)]
                if shared:
                    n = shared[0]
                else:
                    require(all(self.choose(c) == n for c in token), 'need a common script font ' + token)
            if chunks and n == chunks[-1][0]:
                chunks[-1][1] += token
            else:
                chunks.append([n, token])
        return chunks

    def metrics(self, s, size):
        chunks = self.chunks(s)
        x = 0
        runs = []
        left = top = right = bottom = 0
        for n, text in chunks:
            f = self.font(n, size)
            a, b, c, d = f.getbbox(text, anchor='ls')
            runs.append(dict(font=n, text=text, x=x))
            left, top = min(left, x+a), min(top, b)
            right, bottom = max(right, x+c), max(bottom, d)
            x += round(f.getlength(text))
        return runs, left, top, right, bottom


# A space can be visible without being a safe place to wrap.
OPEN = '（【《“‘([〈「『〔{'
CLOSE = '，。；：！？）】、》”’.,;:!?%％‰)]〉」』〕}'
OPS = '=±<>≥≤×÷≈≠∝+−/·⋅→↔⇌∓∼^'
HAN_CHAR = re.compile('[' + HAN + ']')
UNIT = (
    r'(?:[fpnuµμmcdhkMGT]?(?:mol|Hz|Pa|bar|eV|kat|rad|Da|Wb|Gy|Sv|kg|[gmslLJWVANFCΩKHTB])'
    r'|min|hr|h|d|rpm|ppm|ppb|px|dpi|°[CF]?|℃|%|％|‰)'
    r'(?:[⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+|\^?[−+-]?[0-9]+)?(?![A-Za-z])')
UNITS = UNIT + r'(?:[ \u00a0\u2009\u202f·⋅/]+' + UNIT + r')*'
QUANTITY = re.compile(
    r'(?<![A-Za-z])(?:[0-9]+(?:\.[0-9]+)?(?:[eE][−+-]?[0-9]+|[⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)?|%|‰)'
    r'[ \u00a0\u2009\u202f]*' + UNITS +
    r'|(?<![A-Za-z])(?:pH|m/z|OD|pK[aAbB]?) +[−+-]?\d+(?:\.\d+)?')
SUFFIX = re.compile(
    r'(?<=\d)[）)\]]\s+' + UNITS +
    r'|[%％‰]\s*[（(][vwmVWM]/[vwmVWM][)）]'
    r'|(?<![A-Za-z])[A-Za-zα-ωΑ-Ω]{1,3}[₀-₉]*\s+[（(]' + UNITS + r'[)）]'
    r'|\d+(?:\.\d+)?(?:\s*[:：]\s*\d+(?:\.\d+)?)+')


def cuts(s, phrases=()):
    locked = set()
    for pattern in (QUANTITY, SUFFIX):
        for match in pattern.finditer(s):
            locked.update(range(match.start()+1, match.end()))
    for phrase in phrases:
        for match in re.finditer(re.escape(phrase), s):
            locked.update(range(match.start()+1, match.end()))
    for i in range(1, len(s)):
        if i in locked or s[i].isspace():
            continue
        a, b = s[i-1], s[i]
        if a != ' ' and not (HAN_CHAR.match(a) or HAN_CHAR.match(b)):
            continue
        prev = s[:i].rstrip(' ')
        if not prev or (a != ' ' and a.isspace()):
            continue
        if prev[-1] in OPEN + OPS or b in CLOSE + OPS + '–—':
            continue
        if a == ' ' and (prev[-1] == '-' or b == '-'):
            continue
        yield i
    yield len(s)


def wrap(fonts, s, size, width, phrases=()):
    def measure(a, b):
        return fonts.metrics(s[a:b].rstrip(' '), size)
    whole = measure(0, len(s))
    if whole[3]-whole[1] <= width:
        return [(s, whole)]
    # Minimize line count first, then uneven margins and single-character tails.
    best = {0: (0, 0)}
    back = {}
    ends = list(cuts(s, phrases))
    for i, start in enumerate([0]+ends[:-1]):
        if start not in best:
            continue
        count, cost = best[start]
        for end in ends[i:]:
            m = measure(start, end)
            space = width-(m[3]-m[1])
            if space < 0:
                break
            word = s[start:end].rstrip(' ')
            penalty = space*space
            if len(word) == 1:
                penalty += width*width
            if end < len(s) and word[-1] not in '，、。；：）】,;:)' and s[end-1] != ' ':
                penalty += size*size
            score = (count+1, cost+penalty)
            if end not in best or score < best[end]:
                best[end] = score
                back[end] = start, m
    if len(s) not in back:
        return None
    lines = []
    end = len(s)
    while end:
        start, m = back[end]
        lines.append((s[start:end], m))
        end = start
    return lines[::-1]


def layout_box(row):
    x, y, w, h = row['box']
    return (x, y, h, w) if row.get('rotate', 0) in (90, 270) else (x, y, w, h)


def fit(row, blocks, fonts, scale):
    x, y, w, h = [v * scale for v in layout_box(row)]
    phrases = row.get('unbreakable', [])
    require(isinstance(phrases, list) and all(
        isinstance(p, str) and p.strip() and '\n' not in p and
        any(p in b['value'] for b in blocks) for p in phrases), 'unmatched unbreakable phrase ' + row['id'])
    pad = row.get('pad', 2) * scale
    low, high = row.get('min', 12), row['max']
    align = row.get('align', 'center')
    require(all(type(n) is int for n in (low, high, pad)) and 6 <= low <= high <= 512
            and pad >= scale and align in ('left','center','right'), 'invalid typography bounds')
    for px in range(high, low-1, -1):
        size = px * scale
        gap = max(2*scale, round(.19*size))
        rows = []
        for bi, block in enumerate(blocks):
            for pi, paragraph in enumerate(block['value'].split('\n')):
                lines = wrap(fonts, paragraph, size, w - 2*pad, phrases)
                if not lines:
                    break
                rows.extend((bi, pi, raw, m) for raw, m in lines)
            else:
                continue
            break
        else:
            # One consistent baseline step. Include real descenders and superscripts.
            ascent = max(-m[2] for *_, m in rows)
            descent = max(m[4] for *_, m in rows)
            step = max(size, ascent+descent) + gap
            used = (len(rows)-1)*step + ascent+descent
            if used + 2*pad > h:
                continue
            baseline = y + (h-used)//2 + ascent
            lines = []
            for bi, pi, raw, (runs, left, top, right, bottom) in rows:
                extra = w-2*pad-(right-left)
                start = x+pad-left + {'left':0,'center':extra//2,'right':extra}[align]
                for run in runs:
                    run['x'] += start
                lines.append(dict(block=bi, paragraph=pi, raw=raw, y=baseline, runs=runs))
                baseline += step
            return size, lines
    raise ValueError('cannot fit ' + row['id'] + ' at minimum size. Check safe box, phrases and font rules.')
