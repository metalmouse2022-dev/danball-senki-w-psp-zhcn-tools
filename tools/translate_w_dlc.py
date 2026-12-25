"""Draft DLC translations with the project's existing API and terminology."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from time import sleep

import translate_w_api as api
from prepare_w_dlc_text import DLC_TEXT
from merge_w_translation import fixed_terms
from prepare_w_translation import read_json, read_lines, write_lines


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default=api.MODELS[2])
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--batch-size', type=int, default=48)
    parser.add_argument('--review-pending', action='store_true')
    args = parser.parse_args()
    api.CHECKPOINTS = DLC_TEXT / 'api_drafts'
    api.CHECKPOINTS.mkdir(exist_ok=True)
    terms = fixed_terms()
    terms['ミゼルトラウザー'] = {'ja': 'ミゼルトラウザー', 'zh': '米泽尔特劳泽', 'status': 'locked_w'}
    terms = [dict(term, status='reviewed') if term['status'] in ('proposed_w', 'series_reference') else term
             for term in terms.values()]
    widths = defaultdict(list)
    for row in read_lines(DLC_TEXT / 'occurrences.jsonl'):
        if row['status'] == 'translate':
            widths[row['uid']].append(len(row['raw_hex']) // 2)
    rows = [dict(r, min_original_bytes=min(widths[r['id']]), ruby_readings=[])
            for r in read_lines(DLC_TEXT / 'pending.jsonl') if r['status'] == 'translate']
    saved = {r['id']: r for path in sorted(api.CHECKPOINTS.glob('*.json'))
             for r in read_json(path).get('drafts', [])}
    if args.probe:
        print(api.run_batch(rows[:10], terms, args.model), flush=True)
        return
    if args.review_pending:
        unfinished = {r['id'] for r in read_lines(DLC_TEXT / 'review_pending.jsonl')}
        remaining = [r for r in rows if r['id'] in unfinished]
    else:
        remaining = [r for r in rows if r['id'] not in saved]
    size = args.batch_size
    batches = [remaining[i:i + size] for i in range(0, len(remaining), size)]
    prompt = ('这是校对重试。每一条都翻成自然简体中文，译文不能剩日文假名。原文的英文字母、型号、数字、'
              '控制符保持原有写法。攻零、斬零、銃零、射零、打零、衝零分别是攻撃、斬撃、銃撃、射撃、打撃、衝撃。'
              '米泽尔特劳泽、日蚀号、大空弘、风摩桐人、排位首领沿用项目写法。') if args.review_pending else ''
    failures = 0
    with ThreadPoolExecutor(max_workers=3) as pool:
        for batch_index in range(0, len(batches), 3):
            results = list(pool.map(lambda batch: api.run_batch(batch, terms, args.model, extra_prompt=prompt),
                                    batches[batch_index:batch_index + 3]))
            for result in results:
                print(result, flush=True)
                failures = failures + 1 if result.get('error') else 0
            if failures >= 3:
                break
            pause = max((r.get('retry_after_seconds', 0) for r in results), default=0)
            sleep(max(pause, 4))
    saved = {r['id']: r for path in sorted(api.CHECKPOINTS.glob('*.json'))
             for r in read_json(path).get('drafts', [])}
    drafts = [saved[r['id']] for r in rows if r['id'] in saved]
    write_lines(DLC_TEXT / 'drafts.jsonl', drafts)
    print('Accepted drafts:', len(drafts), '/', len(rows), flush=True)


if __name__ == '__main__':
    main()
