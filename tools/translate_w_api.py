"""Translate selected queue rows using the previously configured W Gemini channel."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import http.client
import json
import re
from threading import Lock
import time

from api_v002 import GoogleHTTPError, request
from prepare_w_translation import OUT, CONTROL, read_json, read_lines, write_json

MODELS = ('models/gemini-3.5-flash-lite', 'models/gemini-3.1-flash-lite', 'models/gemini-4-hydrogen')
DAY = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
CHECKPOINTS = OUT / 'api_drafts'
REQUEST_LOG = CHECKPOINTS / f'requests_{DAY}.json'
RETRY_STATUS = CHECKPOINTS / 'hydrogen_retry_status.json'
LOCK = Lock()
PROMPT_VERSION = 2


def convert(rows, terms, extra_prompt=''):
    data = [{'id': i, 'ja': r['ja'], 'b': r['min_original_bytes'], 'readings': r['ruby_readings']}
            for i, r in enumerate(rows)]
    # Include only exact term occurrences in the current batch. Short ambiguous words remain context-sensitive.
    glossary = {x['ja']: x['zh'] for x in terms if x.get('status') in {'locked_w', 'reviewed', 'confirmed'} and
                any((len(x['ja']) >= 3 and x['ja'] in r['ja']) or x['ja'] == r['ja'] for r in rows)}
    prompt = ('你是PSP《纸箱战机W》简体中文本地化译者。输出JSON对象，以数字id为键、译文为值。'
              '每个id恰好一次。只翻日文，保留英文和型号、数字的写法。区分短按钮和对白。'
              '简洁忠实，尽量不超过原句宽度。保留[n]、[p]、[ctl数字:十六进制]原样及顺序。'
              'readings是日文注音参考，不要把注音附在译文中。b是原字节槽参考，通常每个字占2字节。'
              '保留否定、数值、条件、角色关系。不得猜读不确定的专名，优先保留可理解的日文汉字。'
              '术语规则：LBX、CCM 保留原宽度。改装/存档/玩家名/店员沿用。ジオラマ指模型时译场景模型，指战斗地图时译对战场景。'
              + extra_prompt + '本批词汇：' + json.dumps(glossary, ensure_ascii=False) + '\n条目：' + json.dumps(data, ensure_ascii=False))
    payload = {'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
               'generationConfig': {'temperature': 0.15, 'responseMimeType': 'application/json', 'maxOutputTokens': 8192}}
    return payload


def run_batch(rows, terms, model, *, extra_prompt=''):
    payload = convert(rows, terms, extra_prompt)
    timeout = 30
    if model == MODELS[2]:
        payload['generationConfig']['thinkingConfig'] = {'thinkingLevel': 'low'}
        timeout = 75
    digest = hashlib.sha256(json.dumps([model, PROMPT_VERSION, rows, payload], ensure_ascii=False).encode()).hexdigest()
    output = CHECKPOINTS / (digest[:20] + '.json')
    if output.exists():
        previous = read_json(output)
        if not previous['missing']:
            return {'file': output.name, 'cached': True, 'valid': len(previous['drafts'])}
    with LOCK:
        journal = read_json(REQUEST_LOG) if REQUEST_LOG.exists() else {'date_hkt': DAY, 'attempts': []}
        journal.pop('model', None)
        journal.pop('previous_pilot_requests', None)
        used = sum(r.get('model', MODELS[0]) == model for r in journal['attempts']) + (model == MODELS[0])
        if used >= 500:
            raise RuntimeError('Daily model request limit reached')
        journal['attempts'].append({'digest': digest, 'rows': len(rows), 'model': model})
        write_json(REQUEST_LOG, journal)
    try:
        result = request(model + ':generateContent', payload, timeout=timeout)
        response = (result.get('candidates') or [{}])[0]
        raw = ''.join(p.get('text', '') for p in response.get('content', {}).get('parts', []) if not p.get('thought'))
        class JSONObject(list):
            pass
        pairs = json.loads(raw, object_pairs_hook=JSONObject)
        if not isinstance(pairs, JSONObject):
            raise ValueError('response was not an object')
        keys = [p[0] for p in pairs if isinstance(p, (tuple, list)) and len(p) == 2]
        duplicate = {k for k in keys if keys.count(k) > 1}
        drafts = []
        valid = set()
        expected = {str(i): row for i, row in enumerate(rows)}
        for pair in pairs:
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                continue
            key, zh = pair
            if key not in expected or key in duplicate or not isinstance(zh, str) or not zh.strip():
                continue
            row = expected[key]
            if CONTROL.findall(zh) != row['controls'] or '{G:' in zh:
                continue
            valid.add(key)
            drafts.append({'id': row['id'], 'zh': zh.strip(), 'source': model, 'ja': row['ja']})
        report = {'model': model, 'sha256': digest, 'finish_reason': response.get('finishReason'), 'usage': result.get('usageMetadata'),
                  'input_ids': [r['id'] for r in rows], 'drafts': drafts,
                  'missing': [expected[k]['id'] for k in expected if k not in valid],
                  'duplicate_ids': sorted(duplicate), 'extra_ids': sorted(set(keys) - expected.keys())}
        write_json(output, report)
        return {'file': output.name, 'valid': len(drafts), 'missing': len(report['missing'])}
    except (ValueError, RuntimeError, OSError, http.client.HTTPException) as exc:
        reason = str(exc) if re.fullmatch(r'Google (?:HTTP \d+|network connection unavailable)', str(exc)) else type(exc).__name__
        answer = {'sha256': digest, 'valid': 0, 'error': reason}
        if isinstance(exc, GoogleHTTPError) and exc.status in {429, 503}:
            seconds = max(15 if exc.status == 429 else 8, exc.retry_seconds)
            if exc.retry_after:
                try:
                    seconds = max(seconds, int(exc.retry_after))
                except ValueError:
                    try:
                        seconds = max(seconds, int((parsedate_to_datetime(exc.retry_after) - datetime.now(timezone.utc)).total_seconds()))
                    except (ValueError, TypeError):
                        pass
            answer['retry_after_seconds'] = seconds
            if exc.quota_ids:
                answer['quota_ids'] = exc.quota_ids
        return answer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--category', choices=['system', 'catalog', 'story', 'all'], required=True)
    parser.add_argument('--skip', type=int, default=0)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--batch', type=int, default=48)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--interval', type=float, default=0)
    parser.add_argument('--only-pending', action='store_true')
    parser.add_argument('--model', choices=MODELS, default=MODELS[2])
    args = parser.parse_args()
    models = read_json(OUT.parent.parent / 'work/early_v002/api_models.json')
    if args.model not in models:
        raise ValueError('Selected model was not listed by the configured API')
    CHECKPOINTS.mkdir(exist_ok=True)
    is_hydrogen = args.model == MODELS[2]
    if is_hydrogen and RETRY_STATUS.exists():
        status = read_json(RETRY_STATUS)
        if status.get('next_probe_at') and datetime.fromisoformat(status['next_probe_at']) > datetime.now(timezone.utc):
            print(json.dumps(status, ensure_ascii=False), flush=True)
            return
    names = ('system', 'catalog', 'story') if args.category == 'all' else (args.category,)
    # Preserve agent allocations and avoid requesting an already saved draft.
    already = {d['id'] for p in CHECKPOINTS.glob('*.json') if re.fullmatch(r'[0-9a-f]{20}\.json', p.name)
               for d in read_json(p)['drafts']}
    already.update(d['id'] for p in (OUT / 'drafts').glob('*.jsonl')
                   if re.fullmatch(r'(system|catalog|story)_\d+\.jsonl', p.name) for d in read_lines(p))
    already.update(d['id'] for p in (OUT / 'handoff').glob('*_hydrogen.jsonl') for d in read_lines(p))
    rows = [r for name in names for r in list(read_lines(OUT / 'queues' / f'{name}.jsonl'))[args.skip:] if r['id'] not in already]
    if args.only_pending:
        pending = {r['id'] for r in read_lines(OUT / 'translation_pending.jsonl') if r['reason'] == 'pending_translation'}
        rows = [r for r in rows if r['id'] in pending]
    if args.limit is not None:
        rows = rows[:args.limit]
    terms = read_json(OUT / 'glossary.json')
    batches = [rows[i:i + args.batch] for i in range(0, len(rows), args.batch)]
    print(json.dumps({'rows': len(rows), 'batches': len(batches)}), flush=True)
    failures = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for start in range(0, len(batches), args.workers):
            started = time.monotonic()
            tasks = [pool.submit(run_batch, b, terms, args.model) for b in batches[start:start + args.workers]]
            cooldown = 0
            for task in tasks:
                result = task.result()
                failures = failures + 1 if 'error' in result else 0
                cooldown = max(cooldown, result.get('retry_after_seconds', 0))
                print(json.dumps(result), flush=True)
                if is_hydrogen and ('error' in result or result.get('valid') == 0):
                    now = datetime.now(timezone.utc)
                    seconds = max(300, result.get('retry_after_seconds', 0))
                    failed_batch = batches[start + tasks.index(task)]
                    retry = {'model': args.model, 'reason': result.get('error', 'empty validated response'),
                             'failed_at': now.isoformat(), 'next_probe_at': (now + timedelta(seconds=seconds)).isoformat(),
                             'manual_handoff_ids': [row['id'] for row in failed_batch],
                             'quota_ids': result.get('quota_ids', [])}
                    write_json(RETRY_STATUS, retry)
                    with (CHECKPOINTS / 'hydrogen_failures.jsonl').open('a', encoding='utf8', newline='\n') as log:
                        log.write(json.dumps(retry, ensure_ascii=False) + '\n')
                    print(json.dumps({**retry, 'manual_handoff_ids': len(failed_batch)}), flush=True)
                    return
                if is_hydrogen and RETRY_STATUS.exists():
                    write_json(RETRY_STATUS, {'model': args.model, 'status': 'responding', 'next_probe_at': None})
            if failures >= 3:
                break
            if cooldown > 60:
                print(json.dumps({'deferred_after_retry_seconds': cooldown}), flush=True)
                break
            if start + args.workers < len(batches):
                time.sleep(max(cooldown, args.interval - (time.monotonic() - started), 0))


if __name__ == '__main__':
    main()
