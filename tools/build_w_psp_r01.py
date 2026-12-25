"""Transplant the v008 resources onto the verified Japanese disc layout."""

import hashlib
import json
from pathlib import Path
import struct

import pycdlib

from pack_w_images_v007 import Reader, decode
from inventory_w_whiteblocks import entries, payload
from w_iso9660 import SECTOR, align, need, owners, read_at, snapshot


ROOT = Path(__file__).resolve().parents[1]
JP = ROOT / '纸箱战机W JP原版DUMP和DLC/3078 - 纸盒战机W Danball Senki W (Level 5)(JP).iso'
ZH = ROOT / '【AI汉化】PSP Level5《纸箱战机W》/【AI汉化】PSP Level5《纸箱战机W》.iso'
TARGET = ROOT / 'build/NPJH50618_zhCN_PSP_r01.iso'
JP_SHA = '17222f0511ac5448da8faa5cf4a37dfb9db5bad64c01b4223254e220beedd42b'
ZH_SHA = '110110d6c2746aae32a094561118b7ab3dd4366eabcb90fbea0c585ddbd18e32'
INS = '/PSP_GAME/USRDIR/DA2File_psp_ins.cpk'
MAIN = '/PSP_GAME/USRDIR/DA2File_psp.cpk'
INSTALL = '/PSP_GAME/INSDIR/INSDATA.DNS'
PNGS = (
    '/PSP_GAME/ICON0.PNG', '/PSP_GAME/PIC0.PNG', '/PSP_GAME/INSDIR/ICON0.PNG',
    '/PSP_GAME/USRDIR/ICON/ICON0.PNG', '/PSP_GAME/USRDIR/ICON/ICON_NEW.PNG',
    '/PSP_GAME/USRDIR/ICON/ICON_TSS.PNG',
)
BLOCK = 4 * 1024 * 1024


def region(f, offset, size):
    for i in range(0, size, BLOCK):
        yield read_at(f, offset + i, min(size - i, BLOCK))


def region_hash(f, offset, size):
    h = hashlib.sha256()
    for block in region(f, offset, size):
        h.update(block)
    return h.hexdigest()


def copy_region(source, out, offset, size):
    for block in region(source, offset, size):
        out.write(block)


def dual(n):
    return struct.pack('<I', n) + struct.pack('>I', n)


def main():
    partial = TARGET.with_suffix('.iso.partial')
    report_path = TARGET.with_suffix('.json')
    need(not any(p.exists() for p in (TARGET, partial, report_path)), 'refusing to overwrite a build')
    TARGET.parent.mkdir(exist_ok=True)
    old_bytes, donor_bytes = JP.stat().st_size, ZH.stat().st_size
    with JP.open('rb') as jp, ZH.open('rb') as zh:
        need(hashlib.file_digest(jp, 'sha256').hexdigest() == JP_SHA, 'Japanese disc hash differs')
        need(hashlib.file_digest(zh, 'sha256').hexdigest() == ZH_SHA, 'v008 donor hash differs')
        original, occupied = snapshot(jp, old_bytes)
        donor, _ = snapshot(zh, donor_bytes)
        affected = (INS, MAIN, *PNGS)
        for path in (*affected, INSTALL):
            need(owners(occupied, original[path].allocation) == [path], f'nonexclusive extent: {path}')

        ins_start, ins_end = original[INS].allocation
        main_start, main_end = original[MAIN].allocation
        ins_growth = align(donor[INS].size) - (ins_end - ins_start)
        new_main_start = main_start + ins_growth
        new_bytes = old_bytes + ins_growth
        need(ins_growth > 0 and donor[MAIN].size == original[MAIN].size, 'unexpected package sizes')
        need(donor[INS].size % SECTOR == donor[MAIN].size % SECTOR == 0, 'unaligned package')
        need(set(owners(occupied, (ins_start, old_bytes))) == {INS, MAIN}, 'other tail file would move')
        need(ins_end <= main_start and main_end <= old_bytes, 'unexpected disc tail')

        layout = {path: (original[path].lba, donor[path].size) for path in affected}
        layout[MAIN] = (new_main_start // SECTOR, donor[MAIN].size)
        patches = {16 * SECTOR + 80: dual(new_bytes // SECTOR)}
        for path, (lba, size) in layout.items():
            before = original[path]
            patches[before.offset + 2] = dual(lba) + dual(size)
            if path in PNGS:
                need(size <= before.size, f'PNG exceeds original slot: {path}')
                patches[lba * SECTOR] = read_at(zh, donor[path].lba * SECTOR, size)
        previous = 0
        for start, data in sorted(patches.items()):
            need(previous <= start and start + len(data) <= ins_start, 'patch overlaps another patch or package')
            previous = start + len(data)

        with partial.open('xb') as out:
            copy_region(jp, out, 0, ins_start)
            copy_region(zh, out, donor[INS].lba * SECTOR, donor[INS].size)
            copy_region(jp, out, ins_end, main_start - ins_end)
            need(out.tell() == new_main_start, 'main package starts at wrong offset')
            copy_region(zh, out, donor[MAIN].lba * SECTOR, donor[MAIN].size)
            copy_region(jp, out, main_end, old_bytes - main_end)
            need(out.tell() == new_bytes, 'output size differs')
            for start, data in patches.items():
                out.seek(start)
                out.write(data)

        checked = {}
        with partial.open('rb') as out:
            final, used = snapshot(out, partial.stat().st_size)
            need(final.keys() == original.keys(), 'disc file list changed')
            for path, old in original.items():
                if path in layout:
                    need((final[path].lba, final[path].size) == layout[path], f'directory mismatch: {path}')
                    need(owners(used, final[path].allocation) == [path], f'overlapping output slot: {path}')
                    digest = region_hash(out, final[path].lba * SECTOR, final[path].size)
                    need(digest == region_hash(zh, donor[path].lba * SECTOR, donor[path].size), f'transplant differs: {path}')
                    checked[path] = {'lba': final[path].lba, 'bytes': final[path].size, 'sha256': digest}
                else:
                    need(old == final[path], f'unrelated directory record changed: {path}')
            previous = 0
            for start, data in sorted(patches.items()) + [(ins_start, b'')]:
                for a, b in zip(region(jp, previous, start - previous), region(out, previous, start - previous)):
                    need(a == b, f'unrelated original bytes changed before {start:#x}')
                need(read_at(out, start, len(data)) == data, f'patch readback differs at {start:#x}')
                previous = start + len(data)
            need(read_at(out, ins_end + ins_growth, main_start - ins_end) ==
                 read_at(jp, ins_end, main_start - ins_end), 'package gap changed')
            need(read_at(out, main_end + ins_growth, old_bytes - main_end) ==
                 read_at(jp, main_end, old_bytes - main_end), 'original tail bytes changed')
            install = final[INSTALL]
            install_sha = region_hash(out, install.lba * SECTOR, install.size)
            out.seek(0)
            image_sha = hashlib.file_digest(out, 'sha256').hexdigest()
            final_reader, donor_reader = Reader(out, final), Reader(zh, donor)
            sample_sources = ('main/1100/8', 'ins/6580/6', 'ins/6580/11', 'ins/49080/2')
            for source in sample_sources:
                kind, member, index = source.split('/')
                def read_resource(reader):
                    data = reader.arcs[kind].extract(member)
                    return decode(payload(data, entries(data)[int(index)]))
                need(read_resource(final_reader) == read_resource(donor_reader), f'game member differs: {source}')

    reader = pycdlib.PyCdlib()
    reader.open(str(partial))
    try:
        for path in (*affected, INSTALL, '/PSP_GAME/SYSDIR/EBOOT.BIN'):
            record = reader.get_record(iso_path=path)
            need((record.extent_location(), record.data_length) == (final[path].lba, final[path].size),
                 f'independent directory reader disagrees: {path}')
    finally:
        reader.close()
    partial.rename(TARGET)
    report = {
        'iso': str(TARGET), 'sha256': image_sha, 'bytes': new_bytes,
        'japanese_disc': str(JP), 'japanese_disc_sha256': JP_SHA,
        'v008_donor': str(ZH), 'v008_donor_sha256': ZH_SHA, 'transplanted_files': checked,
        'disc_growth_bytes': ins_growth, 'install_data_sha256': install_sha,
        'boot_install_and_other_original_bytes_verified': True, 'sample_members': sample_sources,
        'offline_verified': True, 'runtime_verified': False,
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(f'{TARGET}\n{image_sha}\n{new_bytes} bytes (+{ins_growth})')


if __name__ == '__main__':
    main()
