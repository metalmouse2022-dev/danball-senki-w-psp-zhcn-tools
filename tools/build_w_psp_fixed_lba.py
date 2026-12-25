"""Fit the released translation into the Japanese ISO extents without recoding payloads."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

import pycdlib

from build_w_psp_r01 import INS, MAIN, ROOT, copy_region, dual, region_hash
from inventory_w_whiteblocks import entries
from pack_w_full import Archive, utf, utf_xor
from w_iso9660 import SECTOR, align, need, owners, read_at, snapshot


SOURCE_SHA = '79edb11f738fc8c35d32d36a81ab19943be17eca4b08ae05d997edfc0161800d'
RELEASE = ROOT / '【AI汉化】PSP Level5《纸箱战机W》'
SOURCE = RELEASE / (RELEASE.name + '原盘DUMP母本.iso')
TARGET = ROOT / 'build/W_CN_FIXED.iso'
JP_LAYOUT = ROOT / 'work/investigation_20261116/iso_inventory.json'


def align16(n):
    return (n + 15) & ~15


def sections(data, es):
    """Return bounded stored spans. Stop at external indices or chained SLZ."""
    spans = {}
    head = 32 + len(es) * 32
    for tag, _, size, pos in es:
        if tag == b'-FIR' or not (head <= pos <= len(data) and pos % 16 == 0):
            return None
        if data[pos:pos + 3] == b'SLZ':
            packed, _, chain, header = struct.unpack_from('<IIII', data, pos + 8)
            if chain or header != 32:
                return None
            size = header + packed
        if not size or pos + size > len(data) or spans.setdefault(pos, size) != size:
            return None
    last = head
    for start, size in sorted(spans.items()):
        if start < last:
            return None
        last = start + size
    return spans


def bounds(data):
    es = entries(data)
    spans = sections(data, es)
    if not spans:
        return len(data), len(data)
    head = 32 + len(es) * 32
    end = max(pos + size for pos, size in spans.items())
    if any(data[end:]):
        return len(data), len(data)
    tail = align16(end)
    least, last = head, head
    for pos, size in sorted(spans.items()):
        if any(data[last:pos]):
            return tail, tail
        least, last = align16(least) + size, pos + size
    return tail, align16(least)


def plan_compaction(arc, needed):
    picks = []
    for member, item in arc.members.items():
        if not item['ascii'].startswith('MRON3.00'):
            continue
        size = item['stored_size']
        tail, packed = bounds(arc.extract(member))
        if align(packed) < align(size):
            picks.append((member, size, tail, packed))

    plans = {}
    for move in (False, True):
        def gain(row):
            member, size, tail, packed = row
            return align(plans.get(member, (size, False))[0]) - align(packed if move else tail)

        for member, size, tail, packed in sorted(picks, key=gain, reverse=True):
            limit = packed if move else tail
            before = align(plans.get(member, (size, False))[0])
            saved = min(needed, before - align(limit))
            if saved > 0:
                target = limit if before - saved == align(limit) else before - saved
                plans[member] = (target, move)
                needed -= saved
                if not needed:
                    return plans
    raise ValueError(f'original extent is still short by {needed} bytes')


def compact(data, size, move):
    if not move:
        need(not any(data[size:]), 'tail is not padding')
        return data[:size]
    es = entries(data)
    spans = sections(data, es)
    out = bytearray(data[:32 + len(es) * 32])
    offsets = {}
    for pos, count in sorted(spans.items()):
        out.extend(bytes(align16(len(out)) - len(out)))
        offsets[pos] = len(out)
        out.extend(data[pos:pos + count])
    for i, (_, _, _, pos) in enumerate(es):
        struct.pack_into('<I', out, 32 + i * 32 + 12, offsets[pos])
    need(len(out) <= size, 'member does not fit planned length')
    return out + bytes(size - len(out))


def verify_mron(before, after):
    old, new = entries(before), entries(after)
    a, b = sections(before, old), sections(after, new)
    need(a is not None and b is not None and len(old) == len(new) and before[:32] == after[:32],
         'MRON headers or payload ranges differ')
    aliases = {}
    for i, (o, n) in enumerate(zip(old, new)):
        extra = 32 + i * 32 + 16
        need(o[:3] == n[:3] and before[extra:extra + 16] == after[extra:extra + 16],
             'MRON entry metadata differs')
        p, q = o[3], n[3]
        need(aliases.setdefault(p, q) == q and before[p:p + a[p]] == after[q:q + b[q]],
             'MRON payload or alias differs')


def cpk_header(arc, plans):
    groups = {'L': [], 'H': []}
    stored = 0
    content = 0
    for member, item in arc.members.items():
        size = plans.get(member, (item['stored_size'], False))[0]
        stored += size
        content += align(size)
        groups['L' if size <= 65535 else 'H'].append(dict(ID=int(member), FileSize=size, ExtractSize=size))
    itoc = {key: utf('CpkItoc' + key, [('ID', 2), ('FileSize', fmt), ('ExtractSize', fmt)], groups[key])
            for key, fmt in [('L', 2), ('H', 4)]}
    table = utf('CpkItocInfo', [('FilesL', 4), ('FilesH', 4), ('DataL', 11), ('DataH', 11)],
                [dict(FilesL=len(groups['L']), FilesH=len(groups['H']), DataL=itoc['L'], DataH=itoc['H'])])
    pos, start = arc.info['ItocOffset'], arc.info['ContentOffset']
    data = bytearray(arc.read(0, start))
    header = arc.table(0, b'CPK ')
    flags = {p['magic']: p['encrypted'] for p in arc.packets}
    values = {'ItocSize': 16 + len(table), 'ContentSize': content,
              'EnabledPackedSize': stored, 'EnabledDataSize': stored}
    size = len(header.data)
    data[16:16 + size] = header.data
    for key, value in values.items():
        header.patch(data, 0, key, value)
    if flags['CPK ']:
        data[16:16 + size] = utf_xor(data[16:16 + size])
    need(pos + 16 + len(table) <= start, 'new index exceeds its slot')
    previous_index_end = pos + 16 + arc.packets[1]['size']
    need(not any(data[previous_index_end:start]), 'nonzero data between CPK index and members')
    struct.pack_into('<Q', data, pos + 8, len(table))
    encoded = utf_xor(table) if flags['ITOC'] else table
    data[pos + 16:start] = encoded + bytes(start - pos - 16 - len(encoded))
    return data


def open_arc(f, path, record):
    return Archive(f, dict(path=path, lba=record.lba, size=record.size))


def main(source):
    partial = TARGET.with_suffix('.iso.partial')
    report = TARGET.with_suffix('.json')
    need(not any(p.exists() for p in (TARGET, partial, report)), 'output already exists')
    layout = json.loads(JP_LAYOUT.read_text(encoding='utf8'))
    jp = {f['path']: f for f in layout['files']}
    jp_size = layout['summary']['bytes']
    source_size = source.stat().st_size
    with source.open('rb') as src:
        need(hashlib.file_digest(src, 'sha256').hexdigest() == SOURCE_SHA, 'release ISO differs')
        files, alloc = snapshot(src, source_size)
        ins, main = files[INS], files[MAIN]
        start = ins.allocation[0]
        old_main = jp[MAIN]['lba'] * SECTOR
        growth = ins.size - jp[INS]['size']
        need(main.allocation[0] - old_main == source_size - jp_size == growth > 0, 'unexpected move')
        need(set(owners(alloc, (start, source_size))) == {INS, MAIN}, 'other tail region would move')
        for name, item in jp.items():
            need(name == MAIN or files[name].lba == item['lba'], f'not at Japanese LBA: {name}')
        arc = open_arc(src, INS, ins)
        need(not any(x['compressed'] for x in arc.members.values()), 'outer CPK members must be uncompressed')
        plans = plan_compaction(arc, growth)
        patches = {16 * SECTOR + 80: dual(jp_size // SECTOR), ins.offset + 10: dual(jp[INS]['size']),
                   main.offset + 2: dual(jp[MAIN]['lba'])}
        with partial.open('xb') as dst:
            copy_region(src, dst, 0, start)
            dst.write(cpk_header(arc, plans))
            for member, item in arc.members.items():
                size = item['stored_size']
                raw = arc.read(item['offset'], align(size))
                if member in plans:
                    need(not any(raw[size:]), 'nonzero CPK padding')
                    new = compact(raw[:size], *plans[member])
                    raw = new + bytes(align(len(new)) - len(new))
                dst.write(raw)
            need(dst.tell() == start + jp[INS]['size'], 'compacted CPK size differs')
            copy_region(src, dst, ins.allocation[1], source_size - ins.allocation[1])
            need(dst.tell() == jp_size, 'ISO size differs')
            for pos, data in patches.items():
                dst.seek(pos)
                dst.write(data)

        with partial.open('rb') as dst:
            final, extents = snapshot(dst, jp_size)
            need(final.keys() == files.keys() and all(final[p].lba == r['lba'] for p, r in jp.items()),
                 'Japanese ISO positions not restored')
            need(final[INS].size == jp[INS]['size'] and final[MAIN].size == jp[MAIN]['size'], 'ISO CPK lengths differ')
            for path in (INS, MAIN):
                need(owners(extents, final[path].allocation) == [path], f'overlapping extent: {path}')

            previous = 0
            for pos, data in sorted(patches.items()) + [(start, b'')]:
                need(region_hash(src, previous, pos - previous) == region_hash(dst, previous, pos - previous)
                     and read_at(dst, pos, len(data)) == data, 'unexpected changes outside CPKs')
                previous = pos + len(data)
            suffix = source_size - ins.allocation[1]
            need(region_hash(src, ins.allocation[1], suffix)
                 == region_hash(dst, final[INS].allocation[1], suffix), 'main CPK, gap or disc tail differs')

            check = open_arc(dst, INS, final[INS])
            need(check.members.keys() == arc.members.keys(), 'CPK membership differs')
            for member, item in arc.members.items():
                after = check.members[member]
                size = item['stored_size']
                if member in plans:
                    need(after['stored_size'] == after['unpacked_size'] == plans[member][0], 'new ITOC lengths differ')
                    verify_mron(arc.extract(member), check.extract(member))
                else:
                    need(after['stored_size'] == after['unpacked_size'] == size
                         and arc.read(item['offset'], align(size)) == check.read(after['offset'], align(size)),
                         'unmodified member differs')
            dst.seek(0)
            sha = hashlib.file_digest(dst, 'sha256').hexdigest()

    reader = pycdlib.PyCdlib()
    reader.open(str(partial))
    try:
        for path in (INS, MAIN):
            r = reader.get_record(iso_path=path)
            need((r.extent_location(), r.data_length) == (jp[path]['lba'], jp[path]['size']),
                 f'independent ISO reader disagrees: {path}')
    finally:
        reader.close()

    partial.rename(TARGET)
    details = dict(iso=str(TARGET), bytes=jp_size, sha256=sha, source=str(source), source_sha256=SOURCE_SHA, saved_bytes=growth,
                   disc_layout={p: jp[p] for p in (INS, MAIN)}, cpk_members=len(arc.members),
                   tail_only=sum(not move for _, move in plans.values()),
                   compacted_members=sum(move for _, move in plans.values()), changed_members=plans,
                   offline_verified=True, vita_verified=False)
    report.write_text(json.dumps(details, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(TARGET, sha, jp_size, details['tail_only'], details['compacted_members'], sep='\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=SOURCE)
    main(parser.parse_args().source.resolve())
