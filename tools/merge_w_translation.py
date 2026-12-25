"""Merge draft batches by stable ID, check controls and preserve source literals."""
from collections import Counter, defaultdict
import argparse
import json
import re
import unicodedata

from prepare_w_translation import OUT, CONTROL, KANA, read_json, read_lines, write_json, write_lines

LITERALS = re.compile(r'[0-9０-９A-Za-zＡ-Ｚａ-ｚⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩαβγδΣΩ]+')
TEST_LABEL = re.compile(r'^(?:イベント(?:『|「)|『\d{2}_\d+』|セーブシーケンス(?:\[p\])?$)')
MODEL_SUFFIX = re.compile(r'[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]?(?:\+[0-9０-９]+)?[光水火雷無]?')


def fixed_terms():
    files = [('story_locked_terms.json', 'project_term', 'locked_w'),
             ('catalog_shared_names.json', 'shared_term', 'locked_w'),
             ('story_seed.json', 'boost_term_exact_in_w', 'reviewed'),
             ('story_seed.json', 'w_project_proposal', 'proposed_w'),
             ('system_series_candidates.json', 'draft-series-term', 'series_reference'),
             ('system_series_additions.json', 'draft-series-term', 'series_reference')]
    words = {x['ja']: x for x in read_json(OUT / 'glossary.json')}
    for filename, status, target_status in files:
        src = OUT / 'terms' / filename
        if not src.exists():
            continue
        for record in read_json(src):
            if record.get('status') != status:
                continue
            ja, zh = record['ja'], record['zh']
            if ja in words and words[ja]['status'] == 'locked_w':
                continue
            words[ja] = {'ja': ja, 'zh': zh, 'status': target_status, 'source': f'terms/{filename}',
                         'usage': record.get('usage', '')}
    return dict(sorted(words.items()))


def literal_check(ja, zh):
    source = LITERALS.findall(CONTROL.sub('\0', ja))
    output = LITERALS.findall(CONTROL.sub('\0', zh))
    if source == output:
        return zh
    if [unicodedata.normalize('NFKC', s) for s in source] != [unicodedata.normalize('NFKC', s) for s in output]:
        return None
    restored = iter(source)
    return ''.join(x if CONTROL.fullmatch(x) else LITERALS.sub(lambda _: next(restored), x)
                   for x in re.split(r'(\[(?:n|p|ctl[0-9]+:[a-f0-9]*)\])', zh))


def estimate_bytes(text):
    controls = CONTROL.findall(text)
    return 1 + 2 * len(CONTROL.sub('', text)) + sum(2 + (len(x.partition(':')[2][:-1]) // 2 if ':' in x else 0)
                                                   for x in controls)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--glossary-only', action='store_true')
    args = parser.parse_args()
    words = fixed_terms()
    write_json(OUT / 'glossary.json', list(words.values()))
    if args.glossary_only:
        print('glossary', len(words))
        return
    groups = {g['id']: g for g in read_lines(OUT / 'unique.jsonl')}
    revision_file = OUT / 'source_id_revisions.json'
    source_revisions = {r['old_id']: r for r in read_json(revision_file)} if revision_file.exists() else {}
    revisions_path = OUT / 'reviewed_overrides.jsonl'
    overrides = {r['id']: r for r in read_lines(revisions_path)} if revisions_path.exists() else {}
    catalog_review = OUT / 'terms/catalog_api_review.json'
    if catalog_review.exists():
        for row in read_json(catalog_review):
            if row['id'] in groups and groups[row['id']]['ja'] == row['ja']:
                overrides.setdefault(row['id'], row)
    compositions_path = OUT / 'runtime_compositions.json'
    compositions = read_json(compositions_path) if compositions_path.exists() else []
    composition_parts = {}
    for composition in compositions:
        for part in composition['parts']:
            uid = part['id']
            if uid in composition_parts or uid not in groups or groups[uid]['ja'] != part['ja']:
                raise ValueError(f'Invalid runtime composition part: {uid}')
            composition_parts[uid] = {**part, 'status': 'runtime_composition',
                                      'source': compositions_path.name, 'composition': composition['name']}
    choices = defaultdict(list)
    stale = []
    for file in sorted((OUT / 'drafts').glob('*.jsonl')):
        if not re.fullmatch(r'(system|catalog|story)_\d+\.jsonl', file.name):
            continue
        seen = set()
        for row in read_lines(file):
            uid = row['id']
            if uid in seen:
                raise ValueError(f'duplicate ID in {file.name}: {uid}')
            seen.add(uid)
            if uid not in groups:
                source_revision = source_revisions.get(uid)
                if source_revision and source_revision['id'] in groups and row.get('note'):
                    revised_id = source_revision['id']
                    choices[revised_id].append((3, {**row, 'status': 'agent_source_review', 'source': file.name}))
                    continue
                stale.append({'id': uid, 'draft': file.name})
                continue
            choices[uid].append((3, {**row, 'status': 'agent_draft', 'source': file.name}))
    for file in sorted((OUT / 'api_drafts').glob('*.json')):
        if not re.fullmatch(r'[0-9a-f]{20}\.json', file.name):
            continue
        for row in read_json(file)['drafts']:
            if row['id'] in groups and row['ja'] == groups[row['id']]['ja']:
                choices[row['id']].append((1, {**row, 'status': 'api_draft'}))
            else:
                stale.append({'id': row['id'], 'draft': file.name})
    for row in read_lines(OUT / 'reuse.jsonl'):
        choices[row['id']].append((9 if row['status'] == 'locked_w' else 2, row))

    library, rejected, pending = [], [], []
    tallies = Counter()
    for uid, g in groups.items():
        ja = g['ja']
        term = words.get(ja)
        if term and term['status'] in {'locked_w', 'reviewed'}:
            choices[uid].append((7, {'zh': term['zh'], 'status': 'glossary_reuse', 'source': term['source']}))
        if uid in overrides:
            choices[uid].append((8, {**overrides[uid], 'status': 'reviewed', 'source': 'reviewed_overrides.jsonl'}))
        if uid in composition_parts:
            choices[uid].append((8, composition_parts[uid]))
        ordered = sorted(choices[uid], key=lambda x: x[0], reverse=True)
        for _, candidate in ordered:
            zh = candidate['zh']
            if not isinstance(zh, str) or not zh.strip() or CONTROL.findall(zh) != g['controls'] or '{G:' in zh:
                rejected.append({'id': uid, 'reason': 'invalid text or controls', 'source': candidate['source'], 'zh': zh})
                continue
            original = zh
            zh = literal_check(ja, zh)
            if zh is None:
                rejected.append({'id': uid, 'reason': 'English/number/model mismatch', 'source': candidate['source'], 'zh': original})
                continue
            if KANA.search(CONTROL.sub('', zh)) and candidate['status'] != 'locked_w':
                rejected.append({'id': uid, 'reason': 'untranslated kana', 'source': candidate['source'], 'zh': zh})
                continue
            status = candidate['status']
            oversize = estimate_bytes(zh) > g['min_original_bytes']
            width_fix = original != zh
            library.append({'id': uid, 'category': g['category'], 'ja': ja, 'zh': zh, 'status': status,
                            'source': candidate['source'], 'occurrences': g['count'], 'min_original_bytes': g['min_original_bytes'],
                            'estimated_bytes': estimate_bytes(zh), 'original_slot_estimate_exceeded': oversize,
                            'source_literal_width_restored': width_fix, 'possible_debug_label': bool(TEST_LABEL.search(ja))})
            if status == 'runtime_composition':
                library[-1]['composition'] = candidate['composition']
            tallies['source_' + status] += 1
            tallies['occurrences_with_translation'] += g['count']
            tallies['slot_estimate_exceeded'] += oversize
            tallies['literal_width_restored'] += width_fix
            break
        else:
            pending.append({'id': uid, 'ja': ja, 'reason': 'draft_failed_validation' if ordered else 'pending_translation'})
    # Reuse the translated base only for a confirmed equipment family with an actual source entry.
    equipment = {r['ja']: r for r in library if r['category'] == 'catalog' and not CONTROL.search(r['ja']) and
                 r['status'] in {'agent_draft', 'locked_w', 'reviewed', 'glossary_reuse', 'reuse_candidate'}}
    remaining = []
    for row in pending:
        group = groups[row['id']]
        ja = group['ja']
        if group['category'] != 'catalog' or group['controls']:
            remaining.append(row)
            continue
        for stop in range(len(ja) - 1, max(1, len(ja) - 10), -1):
            model = ja[stop:]
            base = equipment.get(ja[:stop])
            if base is None or not MODEL_SUFFIX.fullmatch(model):
                continue
            zh = base['zh'] + model.replace('無', '无')
            size = estimate_bytes(zh)
            library.append({'id': group['id'], 'category': 'catalog', 'ja': ja, 'zh': zh, 'status': 'model_suffix_reuse',
                            'source': base['id'], 'occurrences': group['count'], 'min_original_bytes': group['min_original_bytes'],
                            'estimated_bytes': size, 'original_slot_estimate_exceeded': size > group['min_original_bytes'],
                            'source_literal_width_restored': False, 'possible_debug_label': False})
            tallies['source_model_suffix_reuse'] += 1
            tallies['occurrences_with_translation'] += group['count']
            tallies['slot_estimate_exceeded'] += size > group['min_original_bytes']
            break
        else:
            remaining.append(row)
    pending = remaining
    write_lines(OUT / 'translation_memory.jsonl', library)
    write_lines(OUT / 'translation_pending.jsonl', pending)
    write_lines(OUT / 'translation_rejected.jsonl', rejected)
    write_json(OUT / 'stale_drafts.json', stale)
    result = {'translated_unique': len(library), 'readable_unique': len(groups), 'glossary_entries': len(words),
              'pending_unique': len(pending), 'rejected_candidates': len(rejected), 'stale_drafts': len(stale), **tallies}
    write_json(OUT / 'translation_progress.json', result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
