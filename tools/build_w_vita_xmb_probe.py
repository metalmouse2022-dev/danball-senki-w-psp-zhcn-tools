"""Restore the two XMB images in a copy of the tested startup alignment build."""
import hashlib
import json

from build_w_psp_r01 import ROOT, copy_region, dual, region_hash
from w_iso9660 import SECTOR, align, need, owners, read_at, snapshot


SOURCE = ROOT / 'build/W_VITA_ALIGN.iso'
TARGET = ROOT / 'build/W_VITA_XMB.iso'
SOURCE_SHA = 'e401be0bd532b6db0297850f69256a1c5d6c60d28a88272297849ce4180eb1fb'
PATHS = {'/PSP_GAME/ICON0.PNG', '/PSP_GAME/PIC0.PNG'}


def main():
    partial = TARGET.with_suffix('.iso.partial')
    report = TARGET.with_suffix('.json')
    need(not any(p.exists() for p in (partial, TARGET, report)), 'output already exists')
    manifest = json.loads((ROOT / 'work/images_v007/system/patches.json').read_text('utf8'))
    originals = {row['path']: row for row in manifest['patches'] if row['path'] in PATHS}
    need(originals.keys() == PATHS, 'missing original XMB images')
    size = SOURCE.stat().st_size
    edits = []
    with SOURCE.open('rb') as src:
        need(hashlib.file_digest(src, 'sha256').hexdigest() == SOURCE_SHA, 'unexpected source ISO')
        records, ranges = snapshot(src, size)
        for path, row in originals.items():
            rec = records[path]
            need((rec.lba, rec.size) == (row['lba'], row['new_size']), 'unexpected XMB record')
            start = rec.lba * SECTOR
            old = (ROOT / row['file']).read_bytes()
            need(len(old) == row['size'] and hashlib.sha256(old).hexdigest() == row['sha256'],
                 'archived PNG differs')
            need(owners(ranges, (start, start + align(len(old)))) == [path], 'restored PNG would overlap')
            need(region_hash(src, start, rec.size) == row['new_sha256'], 'translated PNG differs')
            edits.extend([(rec.offset + 10, dual(len(old))), (start, old)])
        edits.sort()
        with partial.open('xb') as dst:
            previous = 0
            for pos, data in edits:
                need(previous <= pos, 'overlapping edits')
                copy_region(src, dst, previous, pos - previous)
                dst.write(data)
                previous = pos + len(data)
            copy_region(src, dst, previous, size - previous)
        with partial.open('rb') as dst:
            final, _ = snapshot(dst, partial.stat().st_size)
            previous = 0
            for pos, data in edits + [(size, b'')]:
                need(region_hash(src, previous, pos - previous) == region_hash(dst, previous, pos - previous),
                     'unexpected difference outside test ranges')
                need(read_at(dst, pos, len(data)) == data, 'patch readback differs')
                previous = pos + len(data)
            for path, row in originals.items():
                r = final[path]
                need((r.lba, r.size) == (row['lba'], row['size']) and
                     region_hash(dst, r.lba * SECTOR, r.size) == row['sha256'], 'original PNG readback differs')
            dst.seek(0)
            image_sha = hashlib.file_digest(dst, 'sha256').hexdigest()
    partial.rename(TARGET)
    details = dict(iso=TARGET.name, sha256=image_sha, bytes=size, source_sha256=SOURCE_SHA,
                   restored={p: r['sha256'] for p, r in originals.items()}, other_bytes_equal=True,
                   offline_verified=True, vita_test='pending')
    report.write_text(json.dumps(details, indent=2) + '\n', encoding='utf8')
    print(image_sha)


if __name__ == '__main__':
    main()
