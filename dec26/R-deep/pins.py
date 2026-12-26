"""Find literal alternatives in selected sources or verify inline quotes."""
import argparse
import json
import re
from pathlib import Path


def fields(value, pos):
    if isinstance(value, (list, dict)):
        for key, item in (enumerate(value) if isinstance(value, list) else value.items()):
            step = str(key).replace('~', '~0').replace('/', '~1')
            yield from fields(item, pos + '/' + step)
    elif isinstance(value, str) and value.strip():
        yield pos, value


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate JSON key, location is ambiguous')
    return result


def read(spec, draft=False):
    name, _, ptr = spec.partition('#')
    file = Path(name)
    text = file.read_text(encoding='utf-8-sig')
    if file.suffix.lower() == '.json':
        value = json.loads(text, parse_int=str, parse_float=str, object_pairs_hook=unique)
        if (ptr and not ptr.startswith('/')) or re.search(r'~(?![01])', ptr):
            raise ValueError('use file.json#/field/0 or file.json')
        for step in ptr.split('/')[1:]:
            key = step.replace('~1', '/').replace('~0', '~')
            if isinstance(value, dict) and key in value:
                value = value[key]
            elif isinstance(value, list) and re.fullmatch('0|[1-9][0-9]*', key) and int(key) < len(value):
                value = value[int(key)]
            else:
                raise ValueError('unresolved pointer: ' + spec)
        yield from fields(value, file.name + '#' + ptr)
    elif draft:
        yield file.name, text
    else:
        if ptr:
            raise ValueError('only .json takes a pointer: ' + spec)
        pages = text.split('\f')
        for p, page in enumerate(pages, 1):
            prefix = file.name + '#' + (f'p{p}' if len(pages) > 1 else '')
            for n, line in enumerate(page.splitlines(), 1):
                if line.strip():
                    yield prefix + f'L{n}', line


def cuts(text):
    # A literal substring may silently change a number, e.g. "3" inside "−33".
    numbers = re.finditer(r'[+−±-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[Ee][+−-]?\d+)?', text)
    return {i for m in numbers for i in range(m.start()+1, m.end())}


def offsets(text, quote):
    blocked = cuts(text)
    start = text.find(quote)
    while start >= 0:
        if start not in blocked and start + len(quote) not in blocked:
            yield start
        start = text.find(quote, start + 1)


def snippet(text, match):
    # Keep the original offsets. Copying a CRLF through a terminal can change it.
    start, end = match.span()
    left = max(text.rfind('\n', 0, start), text.rfind('\r', 0, start)) + 1
    newline = re.compile(r'[\r\n]').search(text, end)
    right = newline.start() if newline else len(text)
    if right - left <= 180:
        return text[left:right]
    a, b = max(left, start-75), min(right, end+75)
    blocked = cuts(text)
    while a in blocked:
        a -= 1
    while b in blocked:
        b += 1
    return text[a:b]


def find(data, queries, limit):
    patterns = []
    for query in queries:
        terms = [term.strip() for term in query.split('|')]
        if not all(terms) or limit < 1:
            raise ValueError('need nonempty terms and a positive limit')
        patterns.append(re.compile('|'.join(map(re.escape, terms)), re.I))
    hits = [0] * len(queries)
    for pos, text in data.items():
        snippets = {}
        for i, pattern in enumerate(patterns):
            match = pattern.search(text)
            if match:
                hits[i] += 1
                if hits[i] <= limit:
                    quote = snippet(text, match)
                    snippets.setdefault(quote, []).append(str(i+1))
        for quote, ids in snippets.items():
            print(','.join(ids), f'[[{pos} :: {quote}]]')
    for i, count in enumerate(hits, 1):
        print(i, queries[i-1], 'hits', count, 'shown', min(count, limit))


def check(data, draft):
    total = errors = 0
    for at, text in read(draft, draft=True):
        pins = list(re.finditer(r'\[\[(.*?)\]\](?!\])', text, re.S))
        if text.count('[[') != len(pins) or text.count(']]') != len(pins):
            print(at, 'unpaired brackets')
            errors += 1
        for pin in pins:
            total += 1
            here = at + ':L' + str(1 + text.count('\n', 0, pin.start()))
            pos, sep, quote = pin.group(1).partition(' :: ')
            if not sep or not quote.strip():
                print(here, 'use [[location :: exact quote]]')
            elif pos not in data:
                print(here, 'unknown location', pos)
            else:
                matches = offsets(data[pos], quote)
                start = next(matches, None)
                if start is None:
                    print(here, 'quote mismatch at', pos)
                elif next(matches, None) is not None:
                    print(here, 'ambiguous, extend quote at', pos)
                else:
                    print(here, '<-', pos, f'[{start},{start+len(quote)})')
                    continue
            errors += 1
    print('pins', total, 'errors', errors)
    if not total:
        print('no quotes to verify')
    return int(bool(errors or not total))


cli = argparse.ArgumentParser(description=__doc__)
cli.add_argument('source', nargs='+', help='file.txt or file.json#/pointer')
mode = cli.add_mutually_exclusive_group(required=True)
mode.add_argument('-q', action='append', help='literal alternatives joined by |, repeatable')
mode.add_argument('--check', metavar='DRAFT', help='JSON or text containing inline quotes')
cli.add_argument('-n', type=int, default=12, help='show first N hits per query')
args = cli.parse_args()
try:
    data, owners = {}, {}
    for source in args.source:
        path = Path(source.partition('#')[0])
        if owners.setdefault(path.name, path.resolve()) != path.resolve():
            raise ValueError('ambiguous filename: ' + path.name)
        data.update(read(source))
    print('locations', len(data))
    if args.check:
        raise SystemExit(check(data, args.check))
    find(data, args.q, args.n)
except (OSError, ValueError) as exc:
    cli.error(str(exc))
