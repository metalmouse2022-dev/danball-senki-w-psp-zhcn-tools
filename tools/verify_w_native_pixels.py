"""Verify translated pixel glyphs against the original-size font rasters."""
from collections import defaultdict
from pathlib import Path
import struct

import numpy as np

import build_w_full as build
from prepare_w_translation import OUT, read_json, read_lines, write_json
from w_font import FontTexture, Rmd, glyphs, need


def main():
    build.NATIVE_PIXEL_FIX = True
    work = build.ROOT / 'work/full_v005'
    library = {r['id']: r['zh'] for r in read_lines(OUT / 'translation_memory.jsonl')}
    rows = defaultdict(dict)
    for row in read_lines(OUT / 'occurrences.jsonl'):
        if row['uid']:
            rows[row['source']][row['mid']] = library[row['uid']]
    checked = set()
    samples = []
    resources = set()

    def inspect(data, source):
        if data.startswith(b'SeekFile ver1.0 '):
            starts = [i for i in range(2048, len(data), 2048) if data[i:i + 8] == b'MRON3.00']
            for start, end in zip(starts, starts[1:] + [len(data)]):
                inspect(data[start:end], f'{source}/s{start // 2048}')
            return
        count = struct.unpack_from('<I', data, 8)[0]
        entries = [struct.unpack_from('<4sIII', data, 32 + i * 32) for i in range(count)]

        def unpack(index):
            tag, ident, size, offset = entries[index]
            return build.slz.decompress(data, offset) if data[offset:offset + 3] == b'SLZ' else data[offset:offset + size]

        for i, (tag, ident, _, _) in enumerate(entries):
            name = f'{source}/{i}'
            if tag == b'KEES':
                nested = unpack(i)
                if nested.startswith(b'MRON3.00'):
                    inspect(nested, name)
            if name not in rows:
                continue
            font = Rmd(unpack(i))
            if font.cell not in (8, 10, 12, 14):
                continue
            texture_index = next(j for j, entry in enumerate(entries) if entry[:2] == (b'TDMR', ident))
            decoded = glyphs(font, FontTexture(unpack(texture_index)))
            resources.add(name)
            point_size = 12 if font.cell == 14 else font.cell
            for mid, offset, _, _ in font.messages():
                if mid not in rows[name]:
                    continue
                units = build.UNIT.findall(rows[name][mid])
                tokens = list(font.tokens(offset))
                need(len(units) == len(tokens), 'translated unit count differs')
                for unit, token in zip(units, tokens):
                    if token[0] != 'g' or token[1] < 301:
                        continue
                    key = (name, token[1])
                    if key in checked:
                        continue
                    checked.add(key)
                    raster = build.bitmap(point_size, unit)
                    h, w = raster.shape
                    expected = np.zeros((font.cell, font.cell), np.uint8)
                    x, y = (font.cell - w) // 2, (font.cell - h) // 2
                    expected[y:y + h, x:x + w] = np.where(raster >= 128, 255, 0)
                    g = decoded[token[1] - 301]
                    need(np.array_equal(np.asarray(g['bitmap']), expected), f'native raster differs {name} {unit}')
                    need(g['bitmap'].size == (font.cell, font.cell), 'UV cell differs from render quad')
                    need(g['advance'] == max(point_size, w) + 1, 'native glyph advance differs')
                    if name == 'ins/49080/2' and unit in '赢本格':
                        samples.append({'source': name, 'char': unit, 'point_size': point_size,
                                        'native_canvas': [w, h], 'sample_canvas': [font.cell, font.cell],
                                        'advance': g['advance'], 'padding': [x, y], 'source_pixels_identical': True})

    for patch in read_json(work / 'patches.json'):
        kind = 'ins' if '_ins.cpk' in patch['path'] else 'main'
        inspect(Path(patch['file']).read_bytes(), f'{kind}/{patch["member"]}')
    report = {'pixel_font_resources': len(resources), 'glyphs_checked': len(checked),
              'source_font_pixels_preserved': True, 'uv_and_draw_quad_sizes_equal': True,
              'per_glyph_resampling': False, 'samples': samples, 'runtime_verified': False}
    write_json(work / 'native_pixels_audit.json', report)
    print(report)


if __name__ == '__main__':
    main()
