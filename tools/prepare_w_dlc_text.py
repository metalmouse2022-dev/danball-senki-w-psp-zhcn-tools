"""Build the 2.02 text ledger against the accepted base-game translations."""

from collections import Counter, defaultdict
import hashlib
import re
import unicodedata

from prepare_w_translation import ROOT, OUT, CONTROL, DUMMY, KANA, CJK, GLOBAL_CHARS_16, read_json, read_lines, resolve, write_json, write_lines
from PIL import Image
from w_font import GLOBAL_CHARS


WORK = ROOT / 'work/dlc_202'
EXTRACT = WORK / 'extract'
DLC_TEXT = ROOT / 'text/dlc_202'
TEXT_UNITS = re.compile(r'\{G:[^}]+\}|\[(?:n|p|ctl[0-9]+:[a-f0-9]*)\]|.', re.DOTALL)


def comparable(a, b):
    left, right = TEXT_UNITS.findall(a), TEXT_UNITS.findall(b)
    if len(left) != len(right):
        return None
    known = 0
    bindings = {}
    for x, y in zip(left, right):
        if x.startswith('{G:') and len(y) == 1:
            if bindings.setdefault(x[3:-1], y) != y:
                return None
        elif x != y:
            return None
        elif len(x) == 1 and (KANA.search(x) or CJK.search(x)):
            known += 1
    return bindings if known >= 2 else None


def visible_shape(record):
    image = Image.frombytes('L', (record['width'], record['height']), bytes.fromhex(record['alpha']))
    ink = image.point(lambda value: 255 if value >= 128 else 0)
    bounds = ink.getbbox()
    if bounds is not None:
        cropped = ink.crop(bounds)
        return cropped.size, cropped.tobytes()
    return None


def normalized_japanese(text):
    text = unicodedata.normalize('NFKC', text)
    for broken, repaired in (('攻零', '攻撃'), ('狙零', '狙撃'), ('雷零', '雷撃'), ('電零', '電撃'),
                             ('斬零', '斬撃'), ('銃零', '銃撃'), ('射零', '射撃'), ('打零', '打撃'), ('衝零', '衝撃'),
                             ('零破', '撃破'), ('轟走', '暴走'), ('風笠', '風摩'), ('大毓領', '大統領'),
                             ('園係', '関係'), ('追絡', '連絡')):
        text = text.replace(broken, repaired)
    return re.sub(r'\s+', '', text)


def dlc_globals(resource):
    if resource['cell'] == 16 and resource['glyph_count'] - resource['local_count'] == len(GLOBAL_CHARS_16):
        return GLOBAL_CHARS_16
    return GLOBAL_CHARS


def prepare():
    names = {row['key']: row['char'] for row in read_json(ROOT / 'text/glyph_map_seed.json')}
    for path in (*sorted((OUT / 'terms').glob('glyph_review_*.json')), OUT / 'terms/glyph_corrections.json'):
        names.update((row['key'], row['char']) for row in read_json(path) if 'key' in row)
    reviewed_bmp = DLC_TEXT / 'glyph_review.json'
    if reviewed_bmp.exists():
        names.update(read_json(reviewed_bmp))

    # Treat only identical silhouettes at the same pixel size as the same glyph.
    dlc_bitmaps = read_json(EXTRACT / 'glyph_bitmaps.json')
    shapes = defaultdict(set)
    for bank in (read_json(OUT / 'glyph_bitmaps.json'), dlc_bitmaps):
        for key, bmp in bank.items():
            if key in names and (shape := visible_shape(bmp)) is not None:
                shapes[key.split('_')[0], shape].add(names[key])
    same_shape = 0
    for key, bmp in dlc_bitmaps.items():
        if key not in names and (shape := visible_shape(bmp)) is not None:
            guess = shapes[key.split('_')[0], shape]
            if len(guess) == 1:
                names[key] = next(iter(guess))
                same_shape += 1

    base_resources = list(read_lines(OUT / 'resources.jsonl'))
    base_by_sha = defaultdict(list)
    base_by_id = defaultdict(list)
    for row in base_resources:
        if row.get('rows'):
            base_by_sha[row['rmd_sha256']].append(row['source'])
            base_by_id[row['origin'].get('cpk_id'), row['resource_id'], row['cell']].append(row['source'])
    base_occurrences = defaultdict(dict)
    for row in read_lines(OUT / 'occurrences.jsonl'):
        base_occurrences[row['source']][row['table_index']] = row
    library = {row['id']: row for row in read_lines(OUT / 'translation_memory.jsonl')}
    by_ja = defaultdict(set)
    by_normalized = defaultdict(set)
    for row in library.values():
        by_ja[row['ja']].add(row['zh'])
        by_normalized[normalized_japanese(row['ja'])].add(row['zh'])

    dlc_resources = list(read_lines(EXTRACT / 'resources.jsonl'))
    glyph_prefixes = defaultdict(set)
    for row in dlc_resources:
        for key in row.get('glyph_keys', {}).values():
            glyph_prefixes[key.rsplit('_', 1)[-1][:16]].add(key)

    def related_rows(resource, mid):
        key = resource['origin'].get('cpk_id'), resource['resource_id'], resource['cell']
        for source in base_by_id[key]:
            for row in base_by_mid[source].get(mid, []):
                if not row['missing']:
                    yield row

    base_by_mid = defaultdict(lambda: defaultdict(list))
    for source, rows in base_occurrences.items():
        for row in rows.values():
            base_by_mid[source][row['mid']].append(row)

    # Match the same archive member, font resource ID and message ID. Learn a
    # new bitmap reading only from agreeing sentences with visible anchors.
    learned = defaultdict(lambda: defaultdict(set))
    for res in dlc_resources:
        if res['rmd_sha256'] in base_by_sha:
            continue
        for row in res.get('rows', []):
            ja, _, missing, _ = resolve(row, res, res['glyph_keys'], names, {}, global_chars=dlc_globals(res))
            if not missing:
                continue
            related = {(r['ja'], r['source']) for r in related_rows(res, row['mid'])}
            matches = [(text, comparable(ja, text)) for text in {x[0] for x in related}]
            valid = [(text, pairs) for text, pairs in matches if pairs]
            if len(valid) == 1:
                text, pairs = valid[0]
                for prefix, value in pairs.items():
                    learned[prefix][value].add(text)
    inferred = {next(iter(glyph_prefixes[prefix])): next(iter(values))
                for prefix, values in learned.items()
                if len(values) == 1 and len(glyph_prefixes[prefix]) == 1 and len(next(iter(values.values()))) >= 2}
    names.update(inferred)

    messages = []
    unique = {}
    counts = Counter()
    for res in dlc_resources:
        if not res.get('rows'):
            continue
        bases = base_by_sha[res['rmd_sha256']]
        for row in res['rows']:
            exact = [base_occurrences[src].get(row['table_index']) for src in bases]
            exact = [r for r in exact if r and r['raw_hex'] == row['raw_hex']]
            readings = {r['ja'] for r in exact}
            matching = exact[0] if len(readings) == 1 else None
            if matching and res['cell'] != 16:
                ja, controls, missing = matching['ja'], matching['controls'], matching['missing']
            else:
                ja, controls, missing, _ = resolve(row, res, res['glyph_keys'], names, {}, global_chars=dlc_globals(res))
                if missing:
                    known_texts = {r['ja'] for r in related_rows(res, row['mid']) if r['controls'] == controls and comparable(ja, r['ja'])}
                    if len(known_texts) == 1:
                        ja = next(iter(known_texts))
                        missing = []
            visible = CONTROL.sub('', ja)
            if missing:
                status = 'source_review'
                zh = None
            elif DUMMY.fullmatch(visible) or not (KANA.search(visible) or CJK.search(visible)):
                status = 'literal'
                zh = None
            else:
                exact_translations = {library[r['uid']]['zh'] for r in exact if r['uid'] in library and r['ja'] == ja}
                translations = exact_translations or by_ja[ja] or by_normalized[normalized_japanese(ja)]
                if len(translations) == 1 and CONTROL.findall(next(iter(translations))) == controls:
                    zh = next(iter(translations))
                    status = 'reused'
                else:
                    status = 'translate'
                    zh = None
            uid = hashlib.sha256(ja.encode('utf8')).hexdigest()[:20] if status != 'literal' else None
            msg = dict(row, source=res['source'], ja=ja, controls=controls, uid=uid, status=status,
                       cell=res['cell'], zh=zh, missing=missing)
            messages.append(msg)
            counts[status] += 1
            if uid and uid not in unique:
                unique[uid] = dict(id=uid, ja=ja, zh=zh, status=status, source=res['source'],
                                   controls=controls, occurrences=0)
            if uid:
                unique[uid]['occurrences'] += 1

    DLC_TEXT.mkdir(parents=True, exist_ok=True)
    write_lines(DLC_TEXT / 'occurrences.jsonl', messages)
    write_lines(DLC_TEXT / 'unique.jsonl', unique.values())
    pending = [r for r in unique.values() if r['status'] in ('translate', 'source_review')]
    write_lines(DLC_TEXT / 'pending.jsonl', pending)
    write_json(EXTRACT / 'inferred_glyphs.json', inferred)

    known_images = {r['sha256'] for r in read_json(ROOT / 'work/images_v007/inventory.json')['entries']}
    all_images = read_json(EXTRACT / 'images.json')
    # IMGR entries carry image references/metadata; only IMAG holds the actual images here.
    graphics = {r['sha256']: r for r in all_images if r['tag'] == 'IMAG'}
    new_graphics = [r for h, r in graphics.items() if h not in known_images]
    write_json(EXTRACT / 'new_image_candidates.json', new_graphics)
    report = {
        'positions': dict(counts), 'unique': dict(Counter(r['status'] for r in unique.values())),
        'image_positions': sum(r['tag'] == 'IMAG' for r in all_images), 'unique_images': len(graphics),
        'not_found_by_exact_image_hash_in_base': len(new_graphics), 'inferred_glyphs': len(inferred),
        'matched_glyph_silhouettes': same_shape,
    }
    write_json(DLC_TEXT / 'status.json', report)
    print(report)


if __name__ == '__main__':
    prepare()
