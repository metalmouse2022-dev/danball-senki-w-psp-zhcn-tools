"""Align SLZ2 block headers in W's startup resources, without changing their content."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

from build_w_psp_r01 import MAIN, ROOT, copy_region, region_hash
from build_w_psp_fixed_lba import align16, open_arc, sections
from inventory_w_whiteblocks import decode, entries, payload
from w_iso9660 import need, read_at, snapshot


RELEASE = ROOT / '【AI汉化】PSP Level5《纸箱战机W》'
SOURCE = RELEASE / '【AI汉化】PSP《纸箱战机W》v2.iso'
SHA = 'f2bd88a46afb4347f4d5c6615dd7079985d76fa29d43480da898404457293db5'
TARGET = ROOT / 'build/W_VITA_ALIGN.iso'


def blocks(data):
    packed, raw, chain, head = struct.unpack_from('<4I', data, 8)
    unit = data[25] * 1024
    need(not chain and head == 32 and unit and head + packed == len(data), 'unsupported SLZ2 stream')
    p = head
    for start in range(0, raw, unit):
        block_size = struct.unpack_from('<H', data, p)[0]
        output_size = min(unit, raw - start)
        end = p + 2 + (block_size or output_size)
        need(end <= len(data), 'truncated block')
        yield p, end, block_size, output_size
        p = end
    need(p == len(data), 'SLZ2 block boundaries differ')


def aligned_stream(data):
    chunks = list(blocks(data))
    if not any(p & 1 for p, *_ in chunks):
        return data
    out = bytearray(data[:32])
    for i, (p, end, size, output_size) in enumerate(chunks):
        if i + 1 < len(chunks) and size & 1:
            # The game stops once the block's output is complete. Any padding
            # must count towards the stored size used to find the next header.
            need(size not in (output_size, output_size - 1, 65535), 'padding would select raw block path')
            out += struct.pack('<H', size + 1) + data[p + 2:end] + b'\0'
        else:
            out += data[p:end]
    struct.pack_into('<I', out, 8, len(out) - 32)
    return bytes(out)


def align_member(data):
    es = entries(data)
    spans = sections(data, es)
    need(spans is not None, 'unsupported startup MRON')
    head = 32 + len(es) * 32
    out = bytearray(data)
    offsets = {}
    updated = set()
    src_end = dst_end = head
    for pos, count in sorted(spans.items()):
        need(not any(data[src_end:pos]), 'unexpected data in startup MRON padding')
        src_end = pos + count
        old = data[pos:src_end]
        new = aligned_stream(old) if old.startswith(b'SLZ\x02') and old[25] else old
        place = max(pos, align16(dst_end))
        dst_end = place + len(new)
        need(dst_end <= len(out), 'aligned stream exceeds original MRON slot')
        if new != old:
            updated.add(pos)
        out[place:dst_end] = new
        offsets[pos] = place
    need(not any(data[src_end:]), 'unexpected data at end of startup MRON')
    last = head
    for pos, count in sorted(spans.items()):
        place = offsets[pos]
        out[last:place] = bytes(place - last)
        last = place + (32 + struct.unpack_from('<I', out, place + 8)[0]
                        if pos in updated else count)
    out[last:] = bytes(len(out) - last)
    for i, e in enumerate(es):
        struct.pack_into('<I', out, 32 + 32 * i + 12, offsets[e[3]])
    return bytes(out), {i for i, e in enumerate(es) if e[3] in updated}


def verify(before, after, changed):
    old, new = entries(before), entries(after)
    need(len(before) == len(after) and len(old) == len(new) and before[:32] == after[:32], 'MRON size/header differs')
    need(sections(after, new) is not None, 'MRON ranges overlap')
    for i, (a, b) in enumerate(zip(old, new)):
        start = 48 + i * 32
        need(a[:3] == b[:3] and before[start:start + 16] == after[start:start + 16], 'resource metadata differs')
        v, w = payload(before, a), payload(after, b)
        if i in changed:
            need(v[:8] == w[:8] and v[12:32] == w[12:32] and decode(v) == decode(w), 'decoded payload differs')
        else:
            need(v == w, 'unrelated payload differs')
        if w.startswith(b'SLZ\x02') and w[25]:
            need(all(not ((b[3] + p) & 1) for p, *_ in blocks(w)), 'odd block header after alignment')


def main(source):
    partial = TARGET.with_suffix('.iso.partial')
    report = TARGET.with_suffix('.json')
    need(not any(p.exists() for p in (TARGET, partial, report)), 'test output already exists')
    size = source.stat().st_size
    with source.open('rb') as src:
        need(hashlib.file_digest(src, 'sha256').hexdigest() == SHA, 'source differs from the v2 ISO')
        records, _ = snapshot(src, size)
        archive = open_arc(src, MAIN, records[MAIN])
        plan = []
        for member in ('1000', '1100'):
            original = archive.extract(member)
            fixed, changed = align_member(original)
            need(changed, 'expected alignment issue not found')
            plan.append((archive.base + archive.members[member]['offset'], member, original, fixed, changed))
        with partial.open('xb') as dst:
            end = 0
            for pos, _, old, new, _ in plan:
                copy_region(src, dst, end, pos - end)
                dst.write(new)
                end = pos + len(old)
            copy_region(src, dst, end, size - end)
        with partial.open('rb') as dst:
            need(snapshot(dst, size)[0] == records, 'ISO directory changed')
            end = 0
            for pos, _, old, new, changed in plan:
                need(region_hash(src, end, pos - end) == region_hash(dst, end, pos - end), 'unrelated bytes differ')
                actual = read_at(dst, pos, len(new))
                need(actual == new, 'ISO readback differs')
                verify(old, actual, changed)
                end = pos + len(old)
            need(region_hash(src, end, size - end) == region_hash(dst, end, size - end), 'unrelated ISO suffix differs')
            dst.seek(0)
            sha = hashlib.file_digest(dst, 'sha256').hexdigest()
    partial.rename(TARGET)
    result = dict(iso=str(TARGET), bytes=size, sha256=sha, source_sha256=SHA,
                  aligned_resources={f'main/{m}': sorted(c) for _, m, _, _, c in plan},
                  offline_verified=True, vita_verified=False,
                  scope='Startup resources only; other archives may still contain unaligned streams.')
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=SOURCE)
    main(parser.parse_args().source)
