"""Test alignment of the install CPK's SLZ2 streams on the C control image."""
import hashlib
import json
import struct

from build_w_psp_fixed_lba import open_arc
from build_w_psp_r01 import INS, ROOT, copy_region, region_hash
from build_w_vita_boot_probe import aligned_stream, blocks
from inventory_w_whiteblocks import decode, entries, index_only, payload, seek_starts
from probe_slz import decode_chunk
from w_iso9660 import SECTOR, need, read_at, snapshot

SOURCE = ROOT / 'build/W_C_INS.iso'
TARGET = ROOT / 'build/W_D_INS_ALIGN.iso'
SOURCE_SHA = '471005106fb66f80f63378fbc2cc80d356b414d9dae701457341de193c5a8098'


def independent_decode(stream):
    return b''.join(decode_chunk(stream[p+2:end], 2, output) if size else stream[p+2:end]
                    for p, end, size, output in blocks(stream))


def collect(data, name, base, edits, read_limit):
    rows = entries(data)
    if index_only(rows):
        return
    for i, row in enumerate(rows):
        old = payload(data, row)
        start = row[3]
        ident = f'{name}/{i}'
        if old.startswith(b'MRON3.00'):
            collect(old, ident, base + start, edits, min(len(old), read_limit - start))
            continue
        if old[:4] != b'SLZ\x02' or not old[25] or row[2] <= old[25] * 1024:
            continue
        if struct.unpack_from('<II', old, 16) != (0, 32):
            continue
        need(start % 2 == 0, 'unaligned SLZ source address')
        new = aligned_stream(old)
        if old == new:
            continue
        boundary = min((r[3] for r in rows if r[3] > start), default=len(data))
        end = start + len(new)
        need(sum(r[3] == start for r in rows) == 1 and end <= min(boundary, read_limit) and
             not any(data[start + len(old):end]), f'{ident}: no verified padding in read range')
        raw = decode(old)
        need(decode(new) == raw == independent_decode(new), f'{ident}: decompressed bytes changed')
        need(all(not (p & 1) for p, *_ in blocks(new)), f'{ident}: header alignment differs')
        edits.append((base + start, new, ident))


def main():
    partial = TARGET.with_suffix('.iso.partial')
    report = TARGET.with_suffix('.json')
    need(not any(p.exists() for p in (TARGET, partial, report)), 'test output already exists')
    size = SOURCE.stat().st_size
    with SOURCE.open('rb') as src:
        need(hashlib.file_digest(src, 'sha256').hexdigest() == SOURCE_SHA, 'C image differs')
        records, _ = snapshot(src, size)
        archive = open_arc(src, INS, records[INS])
        # Only these two SeekFile members in this fixed base have affected streams.
        limits = {}
        for seek_id, index_id, nested in [('54481', '54480', 0), ('59004', '13010', 12)]:
            raw = archive.extract(index_id)
            index = entries(payload(raw, entries(raw)[nested]))
            need(index_only(index), 'expected external segment length table')
            for _, _, length, offset in index:
                limits[(seek_id, offset)] = length
        edits = []
        for key, row in archive.members.items():
            base = archive.base + row['offset']
            if row['ascii'].startswith('MRON3.00'):
                collect(archive.extract(key), key, base, edits, row['stored_size'])
            elif row['ascii'].startswith('SeekFile'):
                data = archive.extract(key)
                starts = seek_starts(data)
                for start, end in zip(starts, starts[1:] + [len(data)]):
                    collect(data[start:end], f'{key}/s{start // SECTOR}', base + start, edits,
                            limits.get((key, start), end - start))
        edits.sort()
        need(len(edits) == 68, 'unexpected number of affected streams')
        for _, _, name in edits:
            parts = name.split('/')
            if parts[1].startswith('s'):
                need((parts[0], int(parts[1][1:]) * SECTOR) in limits, 'missing external length')
        with partial.open('xb') as dst:
            end = 0
            for pos, new, _ in edits:
                need(end <= pos, 'overlapping streams')
                copy_region(src, dst, end, pos - end)
                dst.write(new)
                end = pos + len(new)
            copy_region(src, dst, end, size - end)
        with partial.open('rb') as dst:
            need(snapshot(dst, partial.stat().st_size)[0] == records, 'disc layout changed')
            end = 0
            for pos, new, _ in edits:
                need(region_hash(dst, end, pos-end) == region_hash(src, end, pos-end), 'unexpected ISO difference')
                need(read_at(dst, pos, len(new)) == new, 'stream readback differs')
                end = pos + len(new)
            need(region_hash(dst, end, size-end) == region_hash(src, end, size-end), 'ISO tail differs')
            dst.seek(0)
            digest = hashlib.file_digest(dst, 'sha256').hexdigest()
    partial.rename(TARGET)
    report.write_text(json.dumps(dict(iso=TARGET.name, sha256=digest, base_sha256=SOURCE_SHA,
        aligned_streams=[n for _, _, n in edits], offline_verified=True, vita_test='pending'), indent=2) + '\n',
        encoding='utf8')
    print(digest)


if __name__ == '__main__':
    main()
