"""Build the searchable text ledger, exact reuse groups and translation queues."""
from collections import Counter, defaultdict
import csv
import hashlib
import json
import re
import time

from extract_w_text import OUT, ROOT, write_json
from w_font import GLOBAL_CHARS, ruby_reading
from rmd import decode_message

KANA = re.compile(r'[\u3041-\u30fa\u30fc]')
CJK = re.compile(r'[\u3400-\u9fff]')
CONTROL = re.compile(r'\[(?:n|p|ctl[0-9]+:[a-f0-9]*)\]')
RUBY = re.compile(r'\[ruby:[^\]]*\]|\[/ruby\]')
DUMMY = re.compile(r'(?:[\s　]*|[ＤD][ＵU][ＭM][ＭM][ＹY](?:[ _0-9０-９-]*)|[-―…・]+)', re.IGNORECASE)
PRIOR = ROOT.parent / '纸箱战机1加强版/text/full'
GLOBAL_CHARS_16 = ''.join(char for char in GLOBAL_CHARS if not 'Ａ' <= char <= 'Ｚ')


def read_json(file):
    return json.loads(file.read_text(encoding='utf8'))


def read_lines(file):
    with file.open(encoding='utf8') as stream:
        yield from (json.loads(line) for line in stream if line.strip())


def write_lines(file, rows):
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_suffix(file.suffix + '.tmp')
    with temp.open('w', encoding='utf8', newline='\n') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n')
    for attempt in range(8):
        try:
            temp.replace(file)
            break
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.25)


def category(source, mid):
    if source in ('main/1000/99', 'main/1000/101'):
        return 'catalog'
    if source.startswith(('main/1100/', 'ins/1047/', 'ins/1049/', 'ins/1104/')):
        return 'system'
    if source.startswith(('main/1000/89', 'main/1000/91')):
        return 'system' if 17000 <= mid < 20000 else 'catalog'
    return 'story'


def reading(raw):
    values = {0x50: 'ん', 0xA0: 'ン', 0xA2: 'ー'}
    return ''.join(values[b] if b in values else chr(b + 0x3040) if 1 <= b <= 0x4f else
                   chr(b + 0x3050) if 0x51 <= b <= 0x9f else f'{{{b:02x}}}' for b in raw)


def resolve(row, rec, keys, glyph_names, specific, *, global_chars=None):
    parts = []
    missing = set()
    signature = []
    ruby_parts = []
    global_chars = global_chars or (GLOBAL_CHARS_16 if rec['cell'] == 16 else GLOBAL_CHARS)
    for tok in decode_message(bytes.fromhex(row['raw_hex'])):
        if tok[0] == 'g':
            index = tok[1]
            if index <= 297:
                if index <= len(global_chars):
                    parts.append(global_chars[index - 1])
                else:
                    tag = f'{rec["source"]}:global:{index}'
                    missing.add(tag)
                    parts.append('{G:' + tag + '}')
            else:
                key = keys.get(str(index - 301))
                ch = specific.get((rec['source'], index - 301)) or glyph_names.get(key)
                if ch is None:
                    tag = key.rsplit('_', 1)[-1] if key else f'{rec["source"]}:{index - 301}'
                    missing.add(tag)
                    ch = '{G:' + tag[:16] + '}'
                parts.append(ch)
        else:
            _, number, raw = tok
            if number in (16, 17):
                ruby_parts.append([len(parts), number, reading(raw) if number == 16 else '', raw.hex()])
                continue
            mark = {0: '[n]', 6: '[p]'}.get(number, f'[ctl{number}:{raw.hex()}]')
            parts.append(mark)
            signature.append(mark)
    return ''.join(parts), signature, sorted(missing), ruby_parts


def prior_memory():
    references = defaultdict(set)
    terms = {}
    for item in csv.DictReader((PRIOR / 'glossary.tsv').open(encoding='utf-8-sig'), delimiter='\t'):
        ja, zh = item['日文'], item['简中']
        if ja and zh:
            references[ja].add((zh, 'BOOST/glossary.tsv'))
            terms[ja] = zh
    unique = read_json(PRIOR / 'unique.json')
    for fn in ('reviewed.json', 'reused.json'):
        for mid, zh in read_json(PRIOR / fn).items():
            record = unique.get(mid)
            if record and zh and isinstance(zh, str):
                references[record['ja']].add((zh, f'BOOST/{fn}:{mid}'))
    return references, terms


def main():
    references, old_terms = prior_memory()
    seeds = read_json(ROOT / 'text/glyph_map_seed.json')
    # Correct manual seed readings against the original 14px bitmaps and corresponding 10px IDs.
    overrides = {89: {28: '蒼', 29: '拳', 30: '撃', 83: '摩'}, 91: {28: '蒼', 29: '拳', 30: '撃', 83: '摩'},
                 99: {23: '暴', 59: '爆', 60: '碧'}, 101: {23: '暴', 59: '爆', 60: '碧'}}
    for seed in seeds:
        entry = int(seed['source'].rsplit('_', 1)[1])
        seed['char'] = overrides.get(entry, {}).get(seed['index'], seed['char'])
    names = {r['key']: r['char'] for r in seeds}
    specific = {}
    if (OUT / 'glyph_confirmed.json').exists():
        for record in read_json(OUT / 'glyph_confirmed.json'):
            if 'key' in record:
                names[record['key']] = record['char']
            else:
                specific[record['source'], record['index']] = record['char']
    for file in sorted((OUT / 'terms').glob('glyph_review_*.json')):
        for record in read_json(file):
            key, ch = record['key'], record['char']
            if key in names and names[key] != ch:
                raise ValueError(f'Conflicting visual transcription for {key}')
            names[key] = ch
    revisions = OUT / 'terms/glyph_corrections.json'
    if revisions.exists():
        for record in read_json(revisions):
            names[record['key']] = record['char']
    resources = list(read_lines(OUT / 'resources.jsonl'))
    related = defaultdict(list)
    for rec in resources:
        if rec.get('rows') and rec['glyph_keys']:
            related[(rec['source'].rsplit('/', 1)[0], rec['message_stream_sha256'], rec['local_count'])].append(rec)
    cross = defaultdict(set)
    for tables in related.values():
        if len({r['cell'] for r in tables}) < 2:
            continue
        for index in set.intersection(*(set(r['glyph_keys']) for r in tables)):
            keys = {r['glyph_keys'][index] for r in tables}
            matched = {names[k] for k in keys if k in names}
            if len(matched) == 1:
                for key in keys - names.keys():
                    cross[key].update(matched)
    names.update({k: next(iter(v)) for k, v in cross.items() if len(v) == 1})
    w_records = [r for r in read_json(ROOT / 'text/sample_v001.json') if r['sample_enabled']]
    w_records += read_json(ROOT / 'text/early_v002.json')
    w_exact = {(r['source'].replace('_', '/'), r['message_id']): r for r in w_records}
    for (src, mid), r in list(w_exact.items()):
        for large, small in [('main/1000/89', 'main/1000/91'), ('main/1000/99', 'main/1000/101')]:
            if src == large:
                w_exact[small, mid] = r
    w_terms = read_json(ROOT / 'text/glossary_sample.json') | read_json(ROOT / 'text/glossary_early_v002.json')
    groups = {}
    totals = Counter()
    categories = defaultdict(list)
    occurrences = []
    for rec in resources:
        for row in rec.get('rows', []):
            src, mid = rec['source'], row['mid']
            ja, control, missing, ruby = resolve(row, rec, rec['glyph_keys'], names, specific)
            trusted = w_exact.get((src, mid))
            if trusted:
                lines = trusted['ja'].replace('\n', '[n]')
                ja, missing = lines + ('[p]' if control and control[-1] == '[p]' else ''), []
            bare = CONTROL.sub('', ja)
            section = category(src, mid)
            state = ('unread' if missing else 'dummy' if DUMMY.fullmatch(bare) else
                     'preserve' if not KANA.search(bare) and not CJK.search(bare) else 'ready')
            uid = None
            if state == 'ready':
                # Group exact normalized readable text and control stream only inside the same use category.
                # Furigana identity matters for homographs, so retain reading order in the key.
                # Preserve IDs issued by the first exporter. Keep the actual source bytes in the ledger.
                key = [section, ja, [ruby_reading(bytes.fromhex(x[3])) for x in ruby if x[1] == 16]]
                uid = hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()[:20]
                if uid not in groups:
                    groups[uid] = {'id': uid, 'ja': ja, 'category': section, 'controls': control,
                                   'ruby_readings': [x[2] for x in ruby if x[1] == 16],
                                   'occurrences': [], 'examples': [], 'min_original_bytes': 999999}
                group = groups[uid]
                group['occurrences'].append(row['id'])
                group['min_original_bytes'] = min(group['min_original_bytes'], len(row['raw_hex']) // 2)
                if len(group['examples']) < 3:
                    group['examples'].append(row['id'])
                if trusted:
                    zh = trusted['zh'].replace('\n', '[n]') + ('[p]' if control and control[-1] == '[p]' else '')
                    group['locked_translation'] = zh
            occurrence = {k: row[k] for k in ('id', 'mid', 'table_index', 'text_offset', 'raw_hex', 'width_field', 'height_field')}
            occurrence.update(source=src, cell=rec['cell'], category=section, state=state, uid=uid, ja=ja,
                              controls=control, ruby=ruby, missing=missing)
            occurrences.append(occurrence)
            totals[state] += 1
    source_ja = {g['ja'] for g in groups.values()}
    glossary = [{'ja': k, 'zh': v, 'status': 'locked_w', 'source': 'W v001/v002 term records'} for k, v in w_terms.items()]
    glossary += [{'ja': k, 'zh': v, 'status': 'boost_reference', 'source': 'BOOST glossary.tsv'}
                 for k, v in old_terms.items() if k in source_ja and k not in w_terms]
    reuse = []
    for g in groups.values():
        g['count'] = len(g['occurrences'])
        ja = g['ja']
        if 'locked_translation' in g:
            reuse.append({'id': g['id'], 'zh': g['locked_translation'], 'status': 'locked_w', 'source': 'accepted v002 text'})
            continue
        candidates = references.get(ja, set())
        valid = {x[0] for x in candidates if CONTROL.findall(x[0]) == g['controls']}
        if len(valid) == 1 and (len(ja) >= 5 or g['category'] in ('system', 'catalog')) and ja not in w_terms:
            zh = next(iter(valid))
            reuse.append({'id': g['id'], 'zh': zh, 'status': 'reuse_candidate',
                          'source': sorted(x[1] for x in candidates if x[0] == zh)[0]})
            continue
        categories[g['category']].append({k: v for k, v in g.items() if k not in ('occurrences', 'locked_translation')})
    order = lambda r: (-r['count'], len(r['ja']), r['ja'], r['id'])
    for name in ('system', 'catalog', 'story'):
        categories[name].sort(key=order)
        write_lines(OUT / 'queues' / f'{name}.jsonl', categories[name])
        view = OUT / 'queues' / f'{name}.txt'
        with view.open('w', encoding='utf8', newline='\n') as stream:
            for row in categories[name]:
                stream.write(f'{row["id"]}\t{row["ja"]}\n')
    write_lines(OUT / 'occurrences.jsonl', occurrences)
    write_lines(OUT / 'unique.jsonl', sorted(groups.values(), key=lambda r: r['id']))
    write_lines(OUT / 'reuse.jsonl', reuse)
    if not (OUT / 'glossary.json').exists():
        write_json(OUT / 'glossary.json', glossary)
    state = {'occurrences': dict(totals), 'readable_unique': len(groups), 'exact_duplicate_occurrences': totals['ready'] - len(groups),
             'reuse': dict(Counter(r['status'] for r in reuse)), 'queue_counts': {k: len(v) for k, v in categories.items()},
             'mapped_bitmap_keys': len(names), 'unresolved_glyph_keys': len({m for r in occurrences for m in r['missing']})}
    write_json(OUT / 'translation_manifest.json', state)
    print(json.dumps(state, ensure_ascii=False))


if __name__ == '__main__':
    main()
