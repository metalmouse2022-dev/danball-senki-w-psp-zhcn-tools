"""Repair only ins/6580's two location fonts in a separate v005 diagnostic ISO.

Normal-flow debugger evidence: SLZ +0x18 bit 0 selects decompression with
AMF buffer registration (0x08967270), otherwise plain decompression.
Texture keys reserve their low seven bits for face/mipmap information.
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

from w_font import ROOT, INV, need
from w_iso9660 import snapshot, read_at
from w_slz_opt import compress

sys.path.insert(0, str(INV))
sys.path.insert(0, str(INV / 'references/wars'))
from probe_resources import Archive
from probe_slz import decode_slz
import slz


BASE = ROOT / 'build/NPJH50618_zhCN_full_v005.iso'
BASE_SHA = '8316040a9638f5752b3b849be32fe8d50036787d73b42d2fddb7e3591d7d9d1b'
WORK = ROOT / 'experiments/whiteblock_r01'
TARGET = WORK / 'NPJH50618_v005_whiteblock_r01.iso'
CPK = '/PSP_GAME/USRDIR/DA2File_psp_ins.cpk'
KEYS = {0x006419B4: 0x0F000080, 0x006519B4: 0x0F000100}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def patch_member(data):
    need(data[:8] == b'MRON3.00', 'unexpected location container')
    count = struct.unpack_from('<I', data, 8)[0]
    entries = [struct.unpack_from('<4sIII', data, 32 + i * 32) for i in range(count)]
    positions = sorted(set(e[3] for e in entries))
    ends = dict(zip(positions, positions[1:] + [len(data)]))
    out = bytearray(data)
    changes = []
    for i, (tag, ident, size, pos) in enumerate(entries):
        if ident not in KEYS or tag not in (b'-DMR', b'TDMR'):
            continue
        need(sum(e[3] == pos for e in entries) == 1, 'selected slot has aliases')
        header = bytearray(data[pos:pos + 32])
        raw = slz.decompress(data, pos)
        need(len(raw) == size and header[:4] == b'SLZ\x02', 'unexpected SLZ format')
        value = bytearray(raw)
        if tag == b'-DMR':
            need(struct.unpack_from('<I', raw, 0x78)[0] == 0, 'font count is not zero')
            struct.pack_into('<I', value, 0x78, 1)
            need(value[:0x78] == raw[:0x78] and value[0x7c:] == raw[0x7c:],
                 'font content or layout changed')
            allowed_raw = {0x78}
        else:
            need(raw[:4] == b' FIA' and raw[0x100:0x104] == b' FMA', 'unsupported texture')
            need(raw[0x50:0x60] == raw[0x190:0x1a0], 'buffer UUID link differs')
            need(header[0x18] == 0 and struct.unpack_from('<H', header, 0x1a)[0] == 1,
                 'unexpected text-derived SLZ metadata')
            for offset in (0x20, 0xa8):
                need(struct.unpack_from('<I', raw, offset)[0] == ident, 'image/palette key differs')
                struct.pack_into('<I', value, offset, KEYS[ident])
            header[0x18] = 1
            struct.pack_into('<H', header, 0x1a, 16)
            allowed_raw = set(range(0x20, 0x24)) | set(range(0xa8, 0xac))
            need(value[0xe0:0x100] == raw[0xe0:0x100] and value[0x250:] == raw[0x250:],
                 'palette or pixels changed')
        need(all(a == b or n in allowed_raw for n, (a, b) in enumerate(zip(raw, value))),
             'unplanned raw byte change')
        packed = compress(bytes(value), bytes(header))
        need(slz.decompress(packed) == value and decode_slz(packed)[0] == value,
             'independent SLZ readback failed')
        old_len = 32 + struct.unpack_from('<I', data, pos + 8)[0]
        need(not any(data[pos + old_len:ends[pos]]), 'slot padding is not empty')
        need(len(packed) <= ends[pos] - pos, 'compressed resource exceeds existing slot')
        out[pos:ends[pos]] = packed + bytes(ends[pos] - pos - len(packed))
        changes.append({'entry': i, 'tag': tag.decode('ascii'), 'resource_id': hex(ident),
                        'start': pos, 'end': ends[pos], 'raw_size': size,
                        'old_packed_size': old_len, 'packed_size': len(packed),
                        'raw_sha256': sha(value), 'before_raw_sha256': sha(raw),
                        'slz_header_before': data[pos:pos + 32].hex(),
                        'slz_header_after': packed[:32].hex(),
                        'texture_key': hex(KEYS[ident]) if tag == b'TDMR' else None})
    need({c['entry'] for c in changes} == {5, 6, 10, 11}, 'unexpected selected resources')
    need(len(out) == len(data) and out[:32 + count * 32] == data[:32 + count * 32],
         'MRON directory or length changed')
    selected = {c['entry']: c for c in changes}
    for i, (_, _, size, pos) in enumerate(entries):
        if i in selected:
            need(sha(slz.decompress(out, pos)) == selected[i]['raw_sha256'], 'MRON readback differs')
        else:
            need(out[pos:ends[pos]] == data[pos:ends[pos]], 'unrelated resource changed')
    return bytes(out), changes


def main():
    WORK.mkdir(exist_ok=True)
    partial = TARGET.with_suffix('.iso.partial')
    need(not TARGET.exists() and not partial.exists(), 'refusing to overwrite diagnostic image')
    with BASE.open('rb') as src:
        files, _ = snapshot(src, BASE.stat().st_size)
        r = files[CPK]
        arc = Archive(src, dict(path=CPK, lba=r.lba, size=r.size))
        item = arc.members['6580']
        need(not item['compressed'], 'outer member is compressed')
        old_member = arc.extract('6580')
        new_member, changes = patch_member(old_member)
        member_start = r.lba * 2048 + item['offset']
        need(read_at(src, member_start, len(old_member)) == old_member, 'absolute member offset differs')
        # The diagnostic keys are distinct and absent from the captured active registry.
        live = (ROOT / 'work/whiteblock_live_20261117/ram_natural_e358.bin').read_bytes()
        for key in KEYS.values():
            need(key & 127 == 0, 'texture key uses reserved low bits')
            need(struct.pack('<II', key, 0x44413733) not in live, 'diagnostic key already resident')
        src.seek(0)
        digest = hashlib.sha256()
        with partial.open('xb') as dst:
            while block := src.read(4 * 1024 * 1024):
                digest.update(block)
                dst.write(block)
            need(digest.hexdigest() == BASE_SHA, 'accepted v005 hash differs')
            for c in changes:
                dst.seek(member_start + c['start'])
                dst.write(new_member[c['start']:c['end']])
    (WORK / 'ins_6580.mron').write_bytes(new_member)
    spans = sorted((member_start + c['start'], member_start + c['end']) for c in changes)
    with BASE.open('rb') as src, partial.open('rb') as dst:
        need(partial.stat().st_size == BASE.stat().st_size, 'ISO length changed')
        new_files, _ = snapshot(dst, partial.stat().st_size)
        need(new_files == files, 'ISO directory changed')
        cursor = 0
        for start, end in spans + [(BASE.stat().st_size, BASE.stat().st_size)]:
            need(start >= cursor, 'patch extents overlap')
            while cursor < start:
                n = min(4 * 1024 * 1024, start - cursor)
                need(read_at(src, cursor, n) == read_at(dst, cursor, n), 'unrelated ISO bytes changed')
                cursor += n
            cursor = end
        arc = Archive(dst, dict(path=CPK, lba=r.lba, size=r.size))
        need(arc.members['6580'] == item and arc.extract('6580') == new_member,
             'final CPK index or member differs')
        dst.seek(0)
        final_sha = hashlib.file_digest(dst, 'sha256').hexdigest()
    partial.rename(TARGET)
    report = {'iso': str(TARGET), 'sha256': final_sha, 'source': str(BASE), 'source_sha256': BASE_SHA,
              'iso_size': TARGET.stat().st_size, 'cpk': CPK, 'member': '6580',
              'before_member_sha256': sha(old_member), 'member_sha256': sha(new_member),
              'absolute_changed_slots': spans, 'resources': changes,
              'offline_verified': True, 'runtime_verified': False,
              'scope': 'Only messages 18000/19000 location fonts in ins/6580; not a full fix release',
              'unchanged': ['glyph pixels', 'font metrics', 'text', 'texture dimensions',
                            'raw resource lengths', 'MRON/CPK/ISO directories', 'other ISO bytes']}
    TARGET.with_suffix('.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps({'iso': str(TARGET), 'sha256': final_sha, 'changed_resources': len(changes),
                      'offline_verified': True, 'runtime_verified': False}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
