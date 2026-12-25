"""Sync identical Japanese DLC textures to their accepted v3 ISO counterparts."""

from argparse import ArgumentParser
from collections import defaultdict
from copy import copy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

from build_w_psp_r01 import copy_region, region_hash
from build_w_vita_boot_probe import blocks
from extract_w_text import open_loose_archive
from inventory_w_whiteblocks import decode, entries, index_only, payload, seek_starts, sha
from pack_w_images_v007 import Reader, ROOT, WORK as IMAGES
from w_iso9660 import SECTOR, need, read_at, snapshot

RELEASE = ROOT / '【AI汉化】PSP Level5《纸箱战机W》'
ISO = RELEASE / '【AI汉化】PSP Level5《纸箱战机W》(实机修复v3).iso'
SOURCE = RELEASE / '米泽尔篇DLC汉化（实机修复v3）.zip'
TARGET = ROOT / 'build/米泽尔篇DLC汉化_r05_图片同步.zip'
STAGE = ROOT / 'work/dlc_image_sync/r05_stage'
PACKAGES = ('DA2File_psp_ex01.EDAT', 'DA2File_psp_ex02.EDAT', 'DA2FILE_PSP_OVL.DNS')
ISO_SHA = '10de76786ea8ad7051fb1c7e1fb8fb2530390439bed418ed240b33d1e314e39e'
SOURCE_SHA = '7025a4e889302b1e426b4deaa29dacc8b08607a96c4bdbe15ea6c5b06eb5d93b'


def file_sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def walk(data, name, absolute, read_length, on_image, on_rif, seek_id=None):
    rows = entries(data)
    if index_only(rows):
        if seek_id is not None:
            for _, _, length, offset in rows:
                on_rif(str(seek_id), offset, length)
        return
    for i, row in enumerate(rows):
        tag, ident, raw_size, offset = row
        source = f'{name}/{i}'
        if tag == b'KEES' or data[offset:offset+8] == b'MRON3.00':
            nested = payload(data, row)
            if nested.startswith(b'MRON3.00'):
                walk(nested, source, absolute+offset, min(len(nested), read_length-offset),
                     on_image, on_rif, ident if tag == b'KEES' else None)
            elif nested.startswith(b'SLZ'):
                nested = decode(nested)
                if nested.startswith(b'MRON3.00'):
                    walk(nested, source, -len(nested), len(nested), on_image, on_rif,
                         ident if tag == b'KEES' else None)
        elif tag in (b'GAMI', b'RGMI'):
            on_image(data, rows, row, source, absolute, read_length)


def plan(archive, japanese, donor, stats):
    rif = defaultdict(set)
    changes = []

    def image(data, rows, row, source, base, read_length):
        stats['examined'] += 1
        _, _, raw_size, offset = row
        if raw_size not in japanese:
            return
        old_packed = payload(data, row)
        old_raw = decode(old_packed)
        donors = japanese[raw_size].get(sha(old_raw))
        if not donors:
            return
        boundary = min((r[3] for r in rows if r[3] > offset), default=len(data))
        # Empty DIV records can sit at the next real resource's offset.
        aliases = [r for r in rows if r[3] == offset and r is not row]
        need(len(old_raw) == raw_size and base >= 0 and offset >= 32 + 32 * len(rows) and
             all(r[0] == b'-VID' and r[2] == 0 for r in aliases) and
             offset+len(old_packed) <= min(boundary, read_length), f'cannot verify slot {source}')
        address = base + offset
        for r in donors:
            new_packed = donor(r['source'], r['raw_sha256'])
            if (len(new_packed) <= len(old_packed) and r['raw'] == raw_size and
                    new_packed[:8] == old_packed[:8] and new_packed[12:32] == old_packed[12:32]):
                break
        else:
            raise ValueError(f'no source with matching SLZ metadata and size for {source}')
        if new_packed[:4] == b'SLZ\x02' and new_packed[25]:
            need(all((address + p) % 2 == 0 for p, *_ in blocks(new_packed)),
                 f'unaligned SLZ2 block header at {source}')
        changes.append((address, len(old_packed), new_packed, dict(
            source=source, donor=r['source'], uid=r['uid'], before_sha256=sha(old_raw),
            after_sha256=r['raw_sha256'], offset=address, before_packed=len(old_packed),
            after_packed=len(new_packed), raw_size=raw_size)))

    def index(seek_id, offset, length):
        rif[seek_id, offset].add(length)

    roots = [(k,m) for k,m in archive.members.items() if m['ascii'].startswith(('MRON3.00','SeekFile'))]
    for key, meta in roots:
        if meta['ascii'].startswith('MRON3.00'):
            need(not meta['compressed'], 'compressed CPK member')
            walk(archive.extract(key), key, meta['offset'], meta['stored_size'], image, index)
    for key, meta in roots:
        if meta['ascii'].startswith('SeekFile'):
            need(not meta['compressed'], 'compressed SeekFile member')
            data = archive.extract(key)
            starts = seek_starts(data)
            for a, b in zip(starts, starts[1:] + [len(data)]):
                first = len(changes)
                limits = rif.get((key, a))
                limit = min(limits) if limits else b-a
                walk(data[a:b], f'{key}/s{a//SECTOR}', meta['offset']+a, min(limit, b-a), image, index)
                need(len(changes) == first or bool(limits), f'missing RIF read limit for {key}/{a}')
    return sorted(changes)


def patch_package(pgd, template, path, changes):
    edited = path.with_suffix('.edited')
    n = path.stat().st_size
    with path.open('rb') as src, edited.open('xb') as dst:
        cursor = 0
        for at, budget, new, row in changes:
            need(cursor <= at and at+budget <= n, 'overlapping patch ranges')
            copy_region(src, dst, cursor, at-cursor)
            dst.write(new.ljust(budget, b'\0'))
            cursor = at+budget
        copy_region(src, dst, cursor, n-cursor)
    out = path.with_suffix('.patched')
    subprocess.run([pgd, '--pack', template, edited, out], check=True)
    back = path.with_suffix('.readback')
    subprocess.run([pgd, '--verify', out, back], check=True)
    need(out.stat().st_size == template.stat().st_size and back.stat().st_size == n,
         'unexpected package size')
    with path.open('rb') as src, back.open('rb') as dst:
        need(open_loose_archive(src, path).members == open_loose_archive(dst, back).members,
             'CPK index changed')
        cursor = 0
        for at, budget, new, row in changes:
            need(region_hash(src, cursor, at-cursor) == region_hash(dst, cursor, at-cursor),
                 'bytes changed outside image slot')
            need(read_at(dst, at, budget) == new.ljust(budget, b'\0') and
                 sha(decode(read_at(dst, at, len(new)))) == row['after_sha256'], 'wrong image readback')
            cursor = at+budget
        need(region_hash(src, cursor, n-cursor) == region_hash(dst, cursor, n-cursor), 'tail changed')
    return out


def main(pgd):
    partial = TARGET.with_suffix('.zip.partial')
    need(not TARGET.exists() and not partial.exists(), 'r05 output already exists')
    need(file_sha(ISO) == ISO_SHA and file_sha(SOURCE) == SOURCE_SHA, 'tested v3/r04 inputs differ')
    inventory = {r['source']: r for r in json.loads((IMAGES/'inventory.json').read_text('utf8'))['entries']}
    japanese = defaultdict(lambda: defaultdict(list))
    for row in json.loads((IMAGES/'budget_report.json').read_text('utf8'))['passed']:
        old = inventory[row['source']]
        japanese[old['raw_size']][old['sha256']].append(row)
    report = {}
    STAGE.mkdir(parents=True)
    with ISO.open('rb') as f, zipfile.ZipFile(SOURCE) as zin:
        reader = Reader(f, snapshot(f, ISO.stat().st_size)[0])

        @lru_cache(maxsize=None)
        def donor(name, digest):
            packed = reader.locate(name)[2]
            need(sha(decode(packed)) == digest, f'v3 localized image differs at {name}')
            return packed

        replacements = {}
        for name in PACKAGES:
            entry, = [m for m in zin.namelist() if m.endswith('/'+name)]
            template = STAGE/name
            with zin.open(entry) as src, template.open('xb') as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            plain = template.with_suffix('.cpk')
            subprocess.run([pgd, '--verify', template, plain], check=True)
            stats = {'examined': 0}
            with plain.open('rb') as stream:
                changes = plan(open_loose_archive(stream, plain), japanese, donor, stats)
            report[name] = {**stats, 'images': [r for _, _, _, r in changes]}
            if changes:
                replacements[entry] = patch_package(pgd, template, plain, changes)

        need({2, 28} <= {r['uid'] for package in report.values() for r in package['images']},
             'missing atlases from the reported screens')
        with zipfile.ZipFile(partial, 'x') as zout:
            for entry in zin.infolist():
                replacement = replacements.get(entry.filename)
                with (replacement.open('rb') if replacement else zin.open(entry)) as src:
                    with zout.open(copy(entry), 'w') as dst:
                        shutil.copyfileobj(src, dst, 1 << 20)
        with zipfile.ZipFile(partial) as zout:
            need(zout.namelist() == zin.namelist(), 'ZIP members differ')
            for after, before in zip(zout.infolist(), zin.infolist()):
                need(after.file_size == before.file_size, 'ZIP member size differs')
                replacement = replacements.get(after.filename)
                if replacement:
                    with zout.open(after) as f:
                        need(hashlib.file_digest(f, 'sha256').hexdigest() == file_sha(replacement),
                             'packed EDAT differs from verified output')
                else:
                    need(after.CRC == before.CRC, 'unrelated ZIP member changed')
    partial.rename(TARGET)
    result = dict(zip_sha256=file_sha(TARGET), source_sha256=SOURCE_SHA, iso_sha256=ISO_SHA,
                  packages=report, offline_verified=True, runtime_verified=False)
    TARGET.with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n','utf8')
    for file in STAGE.iterdir():
        file.unlink()
    STAGE.rmdir()
    print({name: len(row['images']) for name, row in report.items()}, flush=True)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('pgd', type=Path, help='compiled w_dlc_read_pgd executable')
    main(parser.parse_args().pgd.resolve())
