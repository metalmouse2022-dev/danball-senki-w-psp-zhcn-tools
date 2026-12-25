"""Bounded read-only comparison with the public Wars readers; never repacks ISO."""
import hashlib
import json
import struct
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
from probe_resources import Archive, OUT, ROOT, save
sys.path.insert(0, str(OUT / 'references' / 'wars'))
import rmd
import slz


def main():
    inventory = json.loads((OUT / 'iso_inventory.json').read_text(encoding='utf8'))
    samples = json.loads((OUT / 'slz_samples.json').read_text(encoding='utf8'))
    slz_results = []
    with (ROOT / '3078.iso').open('rb') as stream:
        archives = {Path(item['path']).name: Archive(stream, item)
                    for item in inventory['files'] if item['path'].endswith('.cpk')}
        for sample in samples:
            try:
                data = archives[sample['cpk']].extract(str(sample['id']))
                offset = sample['offset']
                size = struct.unpack_from('<I', data, offset + 8)[0] + 32
                decoded = slz.decompress(data[offset:offset + size])
                expected = (OUT / 'samples' / sample['output']).read_bytes()
                assert decoded == expected
                slz_results.append({'sample': sample['output'], 'method': data[offset + 3],
                                    'length': len(decoded), 'identical': True})
            except Exception as exc:
                slz_results.append({'sample': sample['output'], 'error': repr(exc)})

    rmd_results = []
    for path in sorted((OUT / 'samples').glob('*_RMD.bin')):
        try:
            data = path.read_bytes()
            obj = rmd.Rmd(data)
            assert obj.msg_table + 16 * obj.msg_count <= obj.text_base
            assert obj.text_base <= obj.glyph_table
            assert obj.glyph_table + 20 * obj.glyph_count <= len(data)
            controls, glyphs = Counter(), Counter()
            previews, errors = [], []
            success = 0
            for index, (mid, offset, width, height) in enumerate(obj.messages()):
                try:
                    assert obj.text_base <= obj.text_base + offset < obj.glyph_table
                    tokens = list(obj.tokens(offset))
                    assert obj.text_base + obj.last_end <= obj.glyph_table
                    raw = data[obj.text_base + offset:obj.text_base + obj.last_end]
                    assert rmd.encode_tokens(tokens) == raw
                    preview = []
                    for tok in tokens:
                        if tok[0] == 'g':
                            value = tok[1]
                            if value >= rmd.LOCAL_BASE:
                                assert value - rmd.LOCAL_BASE < obj.glyph_count - len(rmd.GLOBAL_CHARS)
                                glyphs['local'] += 1
                                preview.append(f'{{G{value-rmd.LOCAL_BASE}}}')
                            elif 1 <= value <= len(rmd.GLOBAL_CHARS):
                                glyphs['global'] += 1
                                preview.append(rmd.GLOBAL_CHARS[value-1])
                            else:
                                glyphs['other'] += 1
                                preview.append(f'{{V{value}}}')
                        else:
                            controls[str(tok[1])] += 1
                            name = rmd.CONTROLS[tok[1]][0]
                            arg = rmd.ruby_reading(tok[2]) if tok[1] == 0x10 else tok[2].hex()
                            preview.append(f'[{name}:{arg}]' if arg else f'[{name}]')
                    if len(previews) < 12:
                        previews.append({'index': index, 'id': mid, 'text_assuming_wars_global_order': ''.join(preview)})
                    success += 1
                except Exception as exc:
                    errors.append({'index': index, 'id': mid, 'error': repr(exc)})
                    if len(errors) >= 12:
                        break
            rmd_results.append({'sample': path.name, 'sha256': hashlib.sha256(data).hexdigest(),
                'version': data[16:48].rstrip(b'\0').decode('ascii'), 'cell': obj.cell,
                'atlas': [obj.atlas_w, obj.atlas_h], 'glyph_count': obj.glyph_count,
                'message_count': obj.msg_count, 'messages_roundtrip': success,
                'controls': dict(controls), 'glyph_tokens': dict(glyphs), 'errors': errors,
                'previews': previews, 'global_order_verified_visually': False})
        except Exception as exc:
            rmd_results.append({'sample': path.name, 'error': repr(exc)})
    report = {'slz': slz_results, 'rmd': rmd_results,
              'scope': 'Only existing bounded samples; no repack, no emulator, no claimed Unicode map for local glyphs.'}
    save('wars_compatibility.json', report)
    print(json.dumps({'slz_identical': sum(r.get('identical', False) for r in slz_results),
        'slz_total': len(slz_results), 'rmd': [{k:v for k,v in r.items() if k != 'previews'} for r in rmd_results]}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
