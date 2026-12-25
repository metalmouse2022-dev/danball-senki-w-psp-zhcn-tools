"""Inventory v005 local-font loading defects and native image-key occupancy."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import struct
import sys

from build_w_whiteblock_probe import BASE, BASE_SHA, sha, slz, Archive
from w_font import ROOT, Rmd, need
from w_iso9660 import snapshot

WORK = ROOT / 'work/whiteblock_v006'


def entries(data):
    need(data[:8] == b'MRON3.00', 'expected MRON')
    count = struct.unpack_from('<I', data, 8)[0]
    need(32 + count * 32 <= len(data), 'MRON directory exceeds container')
    return [struct.unpack_from('<4sIII', data, 32 + i * 32) for i in range(count)]


def index_only(es):
    return bool(es) and all(e[0] == b'-FIR' for e in es)


def payload(data, entry):
    tag, ident, size, start = entry
    if size == 0 and start == len(data):
        return b''
    need(0 <= start < len(data), 'resource position outside container')
    if data[start:start + 3] == b'SLZ':
        length = 32 + struct.unpack_from('<I', data, start + 8)[0]
        need(start + length <= len(data), 'SLZ exceeds container')
        return data[start:start + length]
    need(start + size <= len(data), 'raw resource exceeds container')
    return data[start:start + size]


def decode(packed):
    return slz.decompress(packed) if packed[:3] == b'SLZ' else packed


def seek_starts(data):
    return [p for p in range(2048, len(data), 2048) if data[p:p + 8] == b'MRON3.00']


def image_keys(raw):
    """Walk actual linked AIF chunks; retain every mip/face's normalized key."""
    outer = 0
    result = []
    while outer + 16 <= len(raw):
        magic, size, unused, nxt = struct.unpack_from('<4sIII', raw, outer)
        if magic == b' FIA':
            end = outer + size
            need(end <= len(raw) and size >= 16, 'AIF chunk exceeds payload')
            p = outer + 16
            while p + 16 <= end:
                kind, length, _, step = struct.unpack_from('<4sIII', raw, p)
                if kind in (b'Xgmi', b'Wgmi'):
                    need(p + 24 <= end, 'short image key')
                    lo, hi = struct.unpack_from('<II', raw, p + 16)
                    result.append((lo & 0xffffff80, hi))
                if not step:
                    break
                need(step >= 16 and p + step <= end, 'invalid AIF subchunk link')
                p += step
        if not nxt:
            break
        need(nxt >= 16 and outer + nxt < len(raw), 'invalid outer image link')
        outer += nxt
    return result


def main():
    WORK.mkdir(exist_ok=True)
    reports = {r['source']: r for r in json.loads((ROOT / 'work/full_v005/resource_report.json').read_text('utf8'))}
    expected = {r['source'] for r in json.loads((ROOT / 'experiments/native14_research_r01/NPJH50618_v005_whitecount_probe.json').read_text('utf8'))['resources']}
    targets, refs, segments, seen_reports = [], [], {}, set()
    other_images, other_seek = [], []
    used_keys = set()
    image_cache = {}
    stats = Counter()

    def walk(data, source, seek_id=None):
        if data.startswith(b'SeekFile'):
            starts = seek_starts(data)
            if not starts:
                other_seek.append({'source': source, 'size': len(data), 'after_header_nonzero': bool(any(data[2048:])),
                                   'contains_aif': b' FIA' in data})
                return
            for a, b in zip(starts, starts[1:] + [len(data)]):
                segment = data[a:b]
                es = entries(segment)
                if index_only(es):
                    walk(segment, f'{source}/s{a//2048}')
                    continue
                try:
                    end = max([32 + 32 * len(es)] + [e[3] + len(payload(segment, e)) for e in es])
                except ValueError as error:
                    raise ValueError(f'{source}/s{a//2048}: {error}') from error
                segments[f'{source}/s{a//2048}'] = {'start': a, 'span': b-a, 'payload_end': end}
                walk(segment, f'{source}/s{a//2048}')
            return
        es = entries(data)
        if index_only(es):
            refs.append({'source': source, 'seek_id': seek_id,
                         'entries': [{'index': i, 'id': e[1], 'size': e[2], 'offset': e[3]} for i, e in enumerate(es)]})
            return
        stats['containers'] += 1
        for i, e in enumerate(es):
            tag, ident, size, pos = e
            name = f'{source}/{i}'
            if tag not in (b'-DMR', b'TDMR', b'GAMI', b'KEES') and data[pos:pos+8] != b'MRON3.00':
                continue
            packed = payload(data, e)
            if tag in (b'TDMR', b'GAMI'):
                digest = sha(packed)
                stats['image_entries'] += 1
                if digest not in image_cache:
                    raw = decode(packed)
                    need(len(raw) == size, 'image raw length mismatch')
                    image_cache[digest] = image_keys(raw) if raw.startswith(b' FIA') else []
                    stats['unique_images'] += 1
                    if not raw.startswith(b' FIA'):
                        stats['non_aif_images'] += 1
                        other_images.append({'source': name, 'size': len(raw), 'head': raw[:32].hex(),
                                             'contains_aif': b' FIA' in raw})
                used_keys.update(image_cache[digest])
            elif tag == b'-DMR':
                raw = decode(packed)
                need(len(raw) == size, 'RMD length mismatch')
                fr = Rmd(raw)
                stats['rmd_entries'] += 1
                if name in reports:
                    need(sha(raw) == reports[name]['rmd_sha256'], f'v005 report differs {name}')
                    seen_reports.add(name)
                if fr.fields[18] == 0 and fr.msg_count and fr.atlas_w and fr.glyph_count > 297:
                    need(name in reports, f'unreviewed target {name}')
                    pairs = [j for j, x in enumerate(es) if x[:2] == (b'TDMR', ident)]
                    need(pairs, f'missing texture {name}')
                    ims = [decode(payload(data, es[j])) for j in pairs]
                    need(len({sha(x) for x in ims}) == 1, f'ambiguous texture {name}')
                    im = ims[0]
                    need(sha(im) == reports[name]['texture_sha256'], 'texture report differs')
                    need(im[:4] == b' FIA' and im[0x100:0x104] == b' FMA', 'unsupported target AIF')
                    need(im[0x50:0x60] == im[0x190:0x1a0], 'AMF UUID link differs')
                    need(im[0x20:0x28] == im[0xa8:0xb0], 'palette key differs')
                    h = payload(data, es[pairs[0]])[:32]
                    targets.append({'source': name, 'resource_id': ident, 'texture_entries': pairs,
                                    'rmd_sha256': sha(raw), 'texture_sha256': sha(im),
                                    'old_key': list(struct.unpack_from('<II', im, 0x20)),
                                    'slz_metadata': h[24:28].hex(),
                                    'added_texture': reports[name].get('added_texture', False)})
            else:
                raw = decode(packed)
                if raw.startswith((b'MRON3.00', b'SeekFile')):
                    walk(raw, name, ident if tag == b'KEES' else None)

    with BASE.open('rb') as f:
        files, _ = snapshot(f, BASE.stat().st_size)
        for path, rec in files.items():
            if not path.endswith('.cpk'):
                continue
            arc = Archive(f, dict(path=path, lba=rec.lba, size=rec.size))
            kind = 'ins' if '_ins.cpk' in path else 'main'
            for member, item in arc.members.items():
                if not bytes.fromhex(item['magic']).startswith((b'MRON3.00', b'SeekFile')):
                    continue
                walk(arc.extract(member), f'{kind}/{member}')
                stats['members'] += 1
                if stats['members'] % 1000 == 0:
                    print(dict(stats), flush=True)
    need(seen_reports == reports.keys(), 'font report inventory coverage mismatch')
    need({t['source'] for t in targets} == expected, 'target coverage differs from prior count audit')
    fixed = {'ins/6580/5': 0x0f000080, 'ins/6580/6': 0x0f000100}
    reserved = set(used_keys)
    for lo in fixed.values():
        need((lo, 0x44413733) not in reserved, 'r01 key already occupied in base')
        reserved.add((lo, 0x44413733))
    cursor = 0x0f000180
    for row in sorted(targets, key=lambda x: x['source']):
        if row['source'] in fixed:
            lo = fixed[row['source']]
        else:
            while (cursor, 0x44413733) in reserved:
                cursor += 128
            lo = cursor
            cursor += 128
        row['new_key'] = [lo, 0x44413733]
        reserved.add((lo, 0x44413733))
    need(len({tuple(t['new_key']) for t in targets}) == len(targets), 'new keys collide')
    result = {'base': str(BASE), 'base_sha256': BASE_SHA, 'stats': dict(stats),
              'targets': targets, 'used_keys': [list(x) for x in sorted(used_keys)],
              'seek_references': refs, 'seek_segments': segments,
              'target_metadata_counts': dict(Counter(t['slz_metadata'] for t in targets)),
              'other_images': other_images, 'other_seek': other_seek,
              'reviewed_font_resources': len(seen_reports)}
    (WORK / 'inventory.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps({'targets': len(targets), 'stats': dict(stats), 'key_count': len(used_keys),
                      'seek_reference_tables': len(refs), 'metadata': result['target_metadata_counts']}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
