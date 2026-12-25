"""Bounded read-only SLZ samples. Codec semantics checked against QuickBMS src/unz.c.

Reference: CUE's slz_triace (GPL-3.0-or-later), QuickBMS commit
5315ffe664b88dc09ae783ad17d9dfd252b1c927. This investigation code is not a repacker.
Only the selected samples are supported: stored blocks and chained streams are
not implemented. Compare references/wars/slz.py for those cases and end tokens.
"""
import hashlib
import json
import re
import struct
from pathlib import Path
from probe_resources import Archive, OUT, ROOT, save


def decode_chunk(data, mode, limit):
    pos = 0
    output = bytearray()
    while pos < len(data) and len(output) < limit:
        width = 2 if mode == 3 else 1
        assert pos + width <= len(data)
        flags = int.from_bytes(data[pos:pos + width], 'little')
        pos += width
        for bit in range(8 * width):
            if pos == len(data) or len(output) == limit:
                break
            if flags >> bit & 1:
                assert pos + width <= len(data)
                output.extend(data[pos:pos + width])
                pos += width
            else:
                assert pos + 2 <= len(data)
                lo, hi = data[pos:pos + 2]
                pos += 2
                if mode == 2 and hi >= 0xf0:
                    if hi == 0xf0:
                        length = lo + 0x13
                        assert pos < len(data)
                        value = data[pos]
                        pos += 1
                    else:
                        length, value = (hi & 15) + 3, lo
                    output.extend(bytes([value]) * length)
                else:
                    distance = lo | (hi & 15) << 8
                    length = (hi >> 4) + 3
                    if mode == 3:
                        distance *= 2
                        length = (length - 1) * 2
                    assert 0 < distance <= len(output), (pos, distance, len(output))
                    assert len(output) + length <= limit
                    for _ in range(length):
                        output.append(output[-distance])
            assert len(output) <= limit
    assert len(output) == limit, (len(output), limit)
    # The length-bounded probe leaves end-token / final-flag zeros unconsumed.
    # Wars slz.py documents distance-zero end tokens for types 1 and 3; these
    # bytes must not be treated as disposable padding by a future compressor.
    assert len(data) - pos <= 4 and not any(data[pos:]), (pos, len(data), data[pos:].hex())
    return bytes(output)


def decode_slz(data):
    assert data[:3] == b'SLZ' and len(data) >= 32
    mode = data[3]
    packed, size = struct.unpack_from('<II', data, 8)
    start, = struct.unpack_from('<I', data, 20)
    assert start == 32 and start + packed <= len(data)
    payload = data[start:start + packed]
    chunks = []
    if mode == 0:
        output = payload
    else:
        assert mode in {1, 2, 3}
        output = bytearray()
        pos = 0
        while pos < len(payload):
            length, = struct.unpack_from('<H', payload, pos)
            pos += 2
            assert length and pos + length <= len(payload), (pos, length, len(payload))
            chunk = decode_chunk(payload[pos:pos + length], mode, min(65536, size - len(output)))
            pos += length
            chunks.append({'packed': length, 'unpacked': len(chunk)})
            output.extend(chunk)
    assert len(output) == size, (len(output), size)
    return bytes(output), {'method': mode, 'packed': packed, 'unpacked': size, 'chunks': chunks}


def main():
    iso = json.loads((OUT / 'iso_inventory.json').read_text(encoding='utf8'))
    mron = json.loads((OUT / 'mron_inventory.json').read_text(encoding='utf8'))
    entries = mron['entries']
    picks = []
    for tag in ['PRM-', 'SCE-', 'RMD-', 'RMDT', 'IMAG', 'MESH', 'BIND', 'DIV-', 'FPD-', 'CLP-', 'ATD-']:
        picks.append(next(r for r in entries if r['tag'] == tag and r['unpacked_size'] > 0))
    picks += [next(r for r in entries if r['tag'] == 'PRM-' and r['header'][6:8] == '01'),
              next(r for r in entries if r['cpk'] == 'DA2File_psp.cpk' and r['tag'] == 'RMD-' and r['id2'] == 2),
              next(r for r in entries if r['cpk'] == 'DA2File_psp.cpk' and r['tag'] == 'RMD-' and r['id2'] == 4),
              next(r for r in entries if r['header'][6:8] == '03' and r['magic'].startswith('534c5a')),
              next(r for r in entries if r['header'][6:8] == '00' and r['magic'].startswith('534c5a'))]
    output_dir = OUT / 'samples'
    output_dir.mkdir(exist_ok=True)
    reports = []
    with (ROOT / '3078.iso').open('rb') as stream:
        archives = {Path(i['path']).name: Archive(stream, i) for i in iso['files'] if i['path'].endswith('.cpk')}
        for row in picks:
            rep = dict(row)
            a = archives[row['cpk']]
            m = a.members[str(row['id'])]
            raw = a.read(m['offset'] + row['offset'], m['stored_size'] - row['offset'])
            try:
                data, details = decode_slz(raw)
                assert len(data) == row['unpacked_size']
                name = f"{row['cpk']}_{row['id']}_{row['entry']}_{row['tag'].strip('-')}.bin"
                (output_dir / name).write_bytes(data)
                ascii_strings = [s.decode('ascii') for s in re.findall(rb'[\x20-\x7e]{6,}', data)]
                rep.update({'success': True, 'decoded': details, 'output': name,
                            'sha256': hashlib.sha256(data).hexdigest(), 'first64': data[:64].hex(),
                            'ascii_sample': ascii_strings[:15]})
            except (AssertionError, ValueError, struct.error) as error:
                rep.update({'success': False, 'error': repr(error)})
            reports.append(rep)
            print(json.dumps({k: rep[k] for k in ['cpk','id','entry','tag','unpacked_size','success','decoded','ascii_sample','error'] if k in rep}, ensure_ascii=False))
    save('slz_samples.json', reports)


if __name__ == '__main__':
    main()
