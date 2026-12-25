import os
"""Read-only W resource probe; writes reports only, never modifies either game."""
import hashlib
import json
from collections import Counter
from pathlib import Path
import struct
import sys

sys.dont_write_bytecode = True
PRIOR = Path(os.environ.get('LBX_BOOST_DIR', '../lbx-boost-tools'))
sys.path.insert(0, str(PRIOR / 'tools'))
from boost_cpk import UtfTable, layla_decode

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]


def save(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')


def utf_xor(data):
    # CRI UTF packet transform, independently documented by CriPakTools/CPK.cs.
    key = 0x5f
    result = bytearray()
    for value in data:
        result.append(value ^ key)
        key = key * 0x15 & 0xff
    return bytes(result)


class Archive:
    def __init__(self, stream, item):
        self.stream, self.item = stream, item
        self.base = item['lba'] * 2048
        self.packets = []
        self.info = self.table(0, b'CPK ').row(0)
        if self.info['CpkMode'] == 0:
            self.read_itoc()
            return
        toc = self.table(self.info['TocOffset'], b'TOC ')
        self.etoc = self.table(self.info['EtocOffset'], b'ETOC') if self.info.get('EtocOffset') else None
        assert self.info['ItocOffset'] == self.info['GtocOffset'] == 0, self.info
        offset_base = min(self.info['TocOffset'], self.info['ContentOffset'])
        self.members = {}
        for i in range(toc.count):
            row = toc.row(i)
            path = (row['DirName'] + '/' + row['FileName']).lstrip('/')
            offset = row['FileOffset'] + offset_base
            assert self.info['ContentOffset'] <= offset <= offset + row['FileSize'] <= item['size'], path
            assert offset % self.info['Align'] == 0 and path not in self.members, path
            self.members[path] = {'index': i, 'path': path, 'offset': offset,
                                  'stored_size': row['FileSize'], 'unpacked_size': row['ExtractSize'],
                                  'compressed': row['FileSize'] != row['ExtractSize']}
        assert len(self.members) == self.info['Files']
        ordered = sorted(self.members.values(), key=lambda m: m['offset'])
        for a, b in zip(ordered, ordered[1:]):
            assert a['offset'] + a['stored_size'] <= b['offset'], (a, b)

    def read_itoc(self):
        assert self.info['TocOffset'] == self.info['EtocOffset'] == self.info['GtocOffset'] == 0
        itoc = self.table(self.info['ItocOffset'], b'ITOC')
        info = itoc.row(0)
        binary = struct.unpack_from('>I', itoc.data, 16)[0] + 8
        rows = []
        for key in ['DataL', 'DataH']:
            offset, length = info[key]
            if not length:
                continue
            raw = bytes(itoc.data[binary + offset:binary + offset + length])
            assert len(raw) == length
            table = UtfTable(b'SUB ' + bytes(4) + struct.pack('<Q', length) + raw, 0, b'SUB ')
            rows.extend(table.row(i) for i in range(table.count))
        rows.sort(key=lambda row: row['ID'])
        self.members = {}
        offset = self.info['ContentOffset']
        for index, row in enumerate(rows):
            key = str(row['ID'])
            assert key not in self.members and offset + row['FileSize'] <= self.item['size']
            magic = self.read(offset, min(16, row['FileSize']))
            self.members[key] = {'index': index, 'id': row['ID'], 'path': key, 'offset': offset,
                                 'stored_size': row['FileSize'], 'unpacked_size': row.get('ExtractSize', row['FileSize']),
                                 'compressed': row['FileSize'] != row.get('ExtractSize', row['FileSize']),
                                 'magic': magic.hex(), 'ascii': ''.join(chr(b) if 32 <= b < 127 else '.' for b in magic)}
            offset += (row['FileSize'] + self.info['Align'] - 1) // self.info['Align'] * self.info['Align']
        assert len(rows) == self.info['Files']
        assert offset == self.info['ContentOffset'] + self.info['ContentSize'] == self.item['size']

    def read(self, offset, size):
        assert 0 <= offset <= offset + size <= self.item['size']
        self.stream.seek(self.base + offset)
        value = self.stream.read(size)
        assert len(value) == size
        return value

    def table(self, offset, magic):
        header = self.read(offset, 16)
        assert header[:4] == magic, (offset, header)
        size, = struct.unpack_from('<Q', header, 8)
        original = self.read(offset + 16, size)
        encrypted = not original.startswith(b'@UTF')
        decoded = utf_xor(original) if encrypted else original
        assert decoded.startswith(b'@UTF')
        assert (utf_xor(decoded) if encrypted else decoded) == original
        self.packets.append({'magic': magic.decode('ascii'), 'offset': offset, 'size': size,
                             'encrypted': encrypted, 'xor_roundtrip': True})
        return UtfTable(header + decoded, 0, magic)

    def extract(self, path):
        member = self.members[path]
        data = self.read(member['offset'], member['stored_size'])
        raw = layla_decode(data) if member['compressed'] else data
        assert len(raw) == member['unpacked_size'], path
        return raw


def main():
    inventory = json.loads((OUT / 'iso_inventory.json').read_text(encoding='utf8'))
    reports = []
    with (ROOT / '3078.iso').open('rb') as stream:
        for item in inventory['files']:
            if not item['path'].endswith('.cpk'):
                continue
            cpk = Archive(stream, item)
            members = list(cpk.members.values())
            rep = {'path': item['path'], 'info': cpk.info, 'packets': cpk.packets,
                   'files': len(members), 'compressed': sum(m['compressed'] for m in members),
                   'types': dict(Counter(Path(m['path']).suffix.lower() for m in members)),
                   'members': members}
            reports.append(rep)
            print(json.dumps({k: v for k, v in rep.items() if k != 'members'}, ensure_ascii=False, indent=2))
            keys = [m for m in members if any(s in m['path'].lower() for s in ['font', 'useletter'])]
            print('KEY', json.dumps(keys, ensure_ascii=False))
            print('SAMPLE_NAMES', json.dumps([m['path'] for m in members[:30]], ensure_ascii=False))
            print('MAGIC', Counter(m.get('ascii', '')[:4] for m in members))
            print('FIRST', json.dumps(members[:12], ensure_ascii=False))
    save('cpk_inventory.json', reports)


if __name__ == '__main__':
    main()
