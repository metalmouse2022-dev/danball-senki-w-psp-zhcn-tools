"""Read Lua 5.1 constant pools without executing scripts; bounded investigation."""
import json
from pathlib import Path
import re
import struct
from probe_resources import Archive, OUT, ROOT, save
from probe_slz import decode_slz


def lua_strings(data):
    assert data[:12] == bytes.fromhex('1b4c75615100010404040800'), data[:12].hex()
    pos = 12
    strings = []
    functions = 0

    def take(n):
        nonlocal pos
        assert 0 <= n <= len(data) - pos, (pos, n, len(data))
        result = data[pos:pos + n]
        pos += n
        return result

    def integer():
        return struct.unpack('<I', take(4))[0]

    def string(kind):
        length = integer()
        start = pos
        raw = take(length)
        if length:
            assert raw[-1] == 0
            strings.append((kind, start, raw[:-1]))

    def function():
        nonlocal functions
        functions += 1
        string('source')
        take(12)
        take(integer() * 4)
        for _ in range(integer()):
            kind = take(1)[0]
            if kind == 0:
                pass
            elif kind == 1:
                take(1)
            elif kind == 3:
                take(8)
            elif kind == 4:
                string('constant')
            else:
                raise ValueError(('constant_type', kind, pos))
        for _ in range(integer()):
            function()
        take(integer() * 4)
        for _ in range(integer()):
            string('local')
            take(8)
        for _ in range(integer()):
            string('upvalue')

    function()
    assert pos == len(data), (pos, len(data))
    return strings, functions


def main():
    inventory = json.loads((OUT / 'iso_inventory.json').read_text(encoding='utf8'))
    entries = json.loads((OUT / 'mron_inventory.json').read_text(encoding='utf8'))['entries']
    sce = [r for r in entries if r['tag'] == 'SCE-']
    picks = []
    for group in sorted({r['id'] // 1000 for r in sce}):
        rows = [r for r in sce if r['id'] // 1000 == group]
        picks.append(max(rows, key=lambda r: r['unpacked_size']))
    picks += [next(r for r in sce if r['id'] // 1000 == group) for group in [11, 49, 55]]
    report = []
    with (ROOT / '3078.iso').open('rb') as stream:
        archives = {Path(i['path']).name: Archive(stream, i) for i in inventory['files'] if i['path'].endswith('.cpk')}
        for row in picks:
            result = {k: row[k] for k in ['cpk', 'id', 'entry', 'id1', 'id2', 'unpacked_size']}
            a = archives[row['cpk']]
            m = a.members[str(row['id'])]
            blob = a.read(m['offset'] + row['offset'], m['stored_size'] - row['offset'])
            try:
                data, details = decode_slz(blob)
                assert len(data) == row['unpacked_size']
                strings, functions = lua_strings(data)
                output = f"{row['cpk']}_{row['id']}_{row['entry']}_SCE.bin"
                (OUT / 'samples' / output).write_bytes(data)
                jp = []
                for kind, offset, raw in strings:
                    for enc in ['utf8', 'cp932']:
                        try:
                            value = raw.decode(enc)
                        except UnicodeDecodeError:
                            continue
                        if re.search('[ぁ-んァ-ン一-鿿]', value):
                            jp.append({'kind': kind, 'offset': offset, 'encoding': enc, 'text': value})
                        break
                result.update({'success': True, 'output': output, 'functions': functions, 'strings': len(strings),
                               'jp_count': len(jp), 'jp': jp,
                               'ascii_example': [raw.decode('ascii') for _, _, raw in strings if raw.isascii()][:15]})
            except (AssertionError, ValueError, struct.error) as error:
                result.update({'success': False, 'error': repr(error)})
            report.append(result)
            print(json.dumps({k: v for k, v in result.items() if k not in {'jp', 'ascii_example'}}, ensure_ascii=False))
            if result.get('jp'):
                print(json.dumps(result['jp'][:4], ensure_ascii=False))
    save('lua_samples.json', report)


if __name__ == '__main__':
    main()
