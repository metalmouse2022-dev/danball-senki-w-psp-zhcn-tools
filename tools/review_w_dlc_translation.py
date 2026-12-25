"""Normalize the DLC drafts against terms and preserve the original control sequence."""

import re
import unicodedata

from merge_w_translation import fixed_terms, literal_check, LITERALS
from prepare_w_dlc_text import DLC_TEXT
from prepare_w_translation import CONTROL, KANA, read_json, read_lines, write_json, write_lines


# Scope replacements to the corresponding Japanese text, so existing English
# tokens and similarly named characters keep their intended spelling.
TERMS = {
    'ミゼルトラウザー': ('米泽尔特劳泽', 'Mizer Truser', 'Mizel Trouzer', '米泽尔特劳萨', '米泽尔特劳扎',
                     '米瑟尔特劳泽', '米泽尔特劳瑟', '米泽尔特劳索', '米泽尔裤甲', '米泽尔裤子', '米泽尔特劳赛',
                     '米泽尔裤袜'),
    'ミゼル': ('米泽尔', 'Mizer', 'Mizel', '米瑟尔', '米歇尔', '米杰尔', '米兹尔', '米ゼ尔'),
    'エクリプス': ('日蚀号', 'Eclipse', '蚀月号', '日食号', '月蚀号', '月食号'),
    'ボスランカー': ('排位首领', 'Boss排位者', 'Boss排行者', 'Boss排名者', 'BOSS排名者', '首领排名者'),
    'ボスバトル': ('首领战', 'Boss对战', 'Boss战', 'BOSS战'),
    '風笠': ('风摩桐人', '风笠桐人', '风笠基里托', '风笠奇利特', '风笠基利特', '风摩基里托'),
    '風摩': ('风摩桐人', '风笠桐人', '风摩基里托', '风摩基利特', '风摩奇利特'),
    'デヨ': ('哟', 'deyo', '代哟', '德哟', '哔'),
    'アキレスタンク': ('阿喀琉斯坦克', '阿基里斯坦克', '阿基利斯坦克', '阿基琉斯坦克', '阿喀琉斯战车'),
    'カイオス': ('凯奥斯', '卡奥斯', '卡欧斯', '凯欧斯'),
    'オーレギオン': ('奥雷吉昂', '奥雷ギオン', '奥雷吉翁'),
    'Ｎシティ': ('Ｎ市', 'Nシティ', 'Ｎシティ', 'N市'),
    'セト50': ('赛特50', '塞ト50', '塞特50', '赛托50', '赛托 50'),
}


def polish(source, zh):
    for original, (term, *aliases) in TERMS.items():
        if original in source:
            for alias in aliases:
                zh = zh.replace(alias, term)
    if '零' in source:
        zh = zh.replace('攻零', '攻击').replace('零破', '击败').replace('狙零', '狙击')
    if 'ヒロ' in source:
        zh = re.sub(r'\bhiro\b', '弘', zh, flags=re.IGNORECASE)
    if 'デース' in source:
        zh = zh.replace('デース', '哟')
    if 'ギャッハッハッ' in source:
        zh = zh.replace('ギャッハッハッ', '嘎哈哈')
    zh = zh.replace('っ！', '！').replace('吗ぁ', '吗') if KANA.search(zh) else zh
    if 'ＬＢＸ' in source and 'ＬＢＸ' not in zh:
        zh = zh.replace('LBX', 'ＬＢＸ')
    return zh.strip()


def restore_literals(ja, zh):
    exact = literal_check(ja, zh)
    if exact is not None:
        return exact
    jp = unicodedata.normalize('NFKC', CONTROL.sub('\0', ja))
    cn = unicodedata.normalize('NFKC', CONTROL.sub('\0', zh))
    left, right = LITERALS.findall(jp), LITERALS.findall(cn)
    if [token for token in left if not token.isdigit()] != [token for token in right if not token.isdigit()]:
        return None
    digits = '零一二三四五六七八九'
    for token in set(left):
        if token.isdigit() and left.count(token) > right.count(token):
            if len(token) != 1 or (digits[int(token)] not in cn and (token != '2' or '两' not in cn)):
                return None
    if any(token.isdigit() and right.count(token) > left.count(token) for token in right):
        return None
    return zh


def main():
    rows = {r['id']: r for r in read_lines(DLC_TEXT / 'unique.jsonl')}
    terms = fixed_terms()
    candidates = {}
    for path in sorted((DLC_TEXT / 'api_drafts').glob('*.json'), key=lambda p: p.stat().st_mtime):
        for r in read_json(path).get('drafts', []):
            if r['id'] in rows and r['ja'] == rows[r['id']]['ja']:
                candidates.setdefault(r['id'], []).append(r)
    path = DLC_TEXT / 'reviewed_overrides.jsonl'
    manual = {r['id']: r for r in read_lines(path)} if path.exists() else {}
    library, pending = [], []
    for uid, row in rows.items():
        if row['status'] != 'translate':
            continue
        ja = row['ja']
        drafts = candidates.get(uid, [])
        accepted = None
        if uid in manual:
            accepted = manual[uid]['zh']
        elif ja in terms and terms[ja]['status'] in ('locked_w', 'reviewed', 'proposed_w', 'confirmed'):
            accepted = restore_literals(ja, terms[ja]['zh'])
        if accepted and CONTROL.findall(accepted) != row['controls']:
            accepted = None
        if accepted is None:
            for draft in reversed(drafts):
                zh = polish(ja, draft['zh'])
                if KANA.search(zh) or CONTROL.findall(zh) != row['controls']:
                    continue
                accepted = restore_literals(ja, zh)
                if accepted:
                    break
        if accepted:
            library.append(dict(row, zh=accepted, review='manual' if uid in manual else 'terms_controls_literals'))
        else:
            pending.append(dict(row, previous_zh=drafts[-1]['zh'] if drafts else None))
    write_lines(DLC_TEXT / 'translation_memory.jsonl', library)
    write_lines(DLC_TEXT / 'review_pending.jsonl', pending)
    stats = {'accepted': len(library), 'pending': len(pending), 'pending_with_drafts': sum(bool(r['previous_zh']) for r in pending),
             'accepted_positions': sum(r['occurrences'] for r in library)}
    write_json(DLC_TEXT / 'translation_status.json', stats)
    print(stats)


if __name__ == '__main__':
    main()
