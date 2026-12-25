import os
"""Reinsert the W translation ledger, keeping CPK and SeekFile extents fixed."""
from collections import defaultdict
from functools import lru_cache
import argparse
import hashlib
from pathlib import Path
import re
import struct
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from w_font import ROOT, INV, FontTexture, Rmd, encode_tokens, glyphs, GLOBAL_CHARS, need
from prepare_w_translation import OUT, read_lines, read_json, write_json, CONTROL, GLOBAL_CHARS_16
from build_w_font_growth_probe import resized_texture, align, sha
from w_iso9660 import snapshot, read_at
from w_slz_opt import compress

sys.path.insert(0, str(INV))
from probe_resources import Archive
from probe_slz import decode_slz
import slz

BASE = ROOT / 'experiments/font_growth_r02/NPJH50618_v002_font_growth_r02.iso'
BASE_SHA = '2bcbc32aa5102664bb7f3e854e8b5c69306baa129ff5d8cbafa2c118be181792'
WORK = ROOT / 'work/full_v003'
FONT_METRICS_FIX = False
NATIVE_PIXEL_FIX = False
UNIT = re.compile(r'\[(?:n|p|ctl[0-9]+:[a-f0-9]*)\]|.', re.DOTALL)


@lru_cache(None)
def original_symbols():
    names = {r['key']: r['char'] for r in read_json(ROOT / 'text/glyph_map_seed.json')}
    for path in [*sorted((OUT / 'terms').glob('glyph_review_*.json')),
                 OUT / 'terms/glyph_corrections.json']:
        for row in read_json(path):
            if 'key' in row:
                names[row['key']] = row['char']
    bank = read_json(OUT / 'glyph_bitmaps.json')
    result = {}
    for key, ch in names.items():
        if key in bank:
            b = bank[key]
            result.setdefault((int(key.split('_')[0]), ch), np.frombuffer(bytes.fromhex(b['alpha']), np.uint8).reshape(b['height'], b['width']).copy())
    return result


@lru_cache(None)
def face(cell):
    path = (Path(os.environ.get('LBXW_PIXEL_FONTS_DIR', 'fonts/pixel')) / f'Fusion-Pixel_{cell}px_等宽_简体_v2026.11.10.ttf'
            if cell in (8, 10, 12) else Path('C:/Windows/Fonts/msyh.ttc'))
    return ImageFont.truetype(str(path), cell)


@lru_cache(None)
def bitmap(cell, char):
    font = face(cell)
    if bytes(font.getmask(char)) == bytes(font.getmask('\uffff')):
        if (cell, char) in original_symbols():
            return original_symbols()[cell, char]
        if cell == 12 and (14, char) in original_symbols():
            return original_symbols()[14, char]
        raise ValueError(f'missing {cell}px glyph {char}')
    baseline = cell - (1 if cell in (8, 10, 12) else 2)
    if NATIVE_PIXEL_FIX and cell == 12:
        baseline = 10
    sample = Image.new('L', (64, 64))
    ImageDraw.Draw(sample).text((20, 24), char, font=font, fill=255, anchor='ls')
    box = sample.getbbox()
    if box is None:
        return np.zeros((cell, cell), np.uint8)
    dx = max(0, 20 - box[0])
    if box[2] - 20 + dx > cell:
        dx = cell - (box[2] - 20)
    # Extend a native glyph's vertical canvas when its bearing requires it.
    baseline = max(baseline, 24 - box[1])
    canvas_height = max(cell, box[3] - 24 + baseline)
    canvas_width = max(cell, box[2] - box[0])
    result = Image.new('L', (canvas_width, canvas_height))
    ImageDraw.Draw(result).text((dx, baseline), char, font=font, fill=255, anchor='ls')
    return np.asarray(result).copy()


def layout(tiles, width, height):
    if NATIVE_PIXEL_FIX:
        return shared_border_layout(tiles, width, height)
    rects = {}
    x = y = row_height = 0
    for key, pixels in sorted(tiles.items(), key=lambda p: (-p[1].shape[0], -p[1].shape[1], str(p[0]))):
        h, w = pixels.shape
        if x + w > width:
            x = 0
            y += row_height
            row_height = 0
        if y + h > height:
            return None
        rects[key] = (x, y, x + w, y + h)
        x += w
        row_height = max(row_height, h)
    return rects


def shared_border_layout(tiles, width, height):
    """Share one fully transparent outer row/column between equal-sized cells."""
    groups = defaultdict(list)
    for key, pixels in tiles.items():
        h, w = pixels.shape
        shared = not (pixels[0].any() or pixels[-1].any() or pixels[:, 0].any() or pixels[:, -1].any())
        groups[shared, h, w].append(key)
    rects = {}
    top = 0
    for (shared, h, w), keys in sorted(groups.items(), key=lambda item: (-item[0][0], -item[0][1], -item[0][2])):
        step_x, step_y = w - int(shared), h - int(shared)
        if width < w:
            return None
        columns = 1 + (width - w) // step_x
        for n, key in enumerate(sorted(keys, key=str)):
            x, y = (n % columns) * step_x, top + (n // columns) * step_y
            if y + h > height:
                return None
            rects[key] = (x, y, x + w, y + h)
        top += ((len(keys) - 1) // columns) * step_y + h
    return rects


def compress_words(data, template):
    need(len(data) % 2 == 0, 'word SLZ requires even length')
    payload = bytearray()
    for begin in range(0, len(data), 65536):
        chunk = data[begin:begin + 65536]
        words = struct.unpack('<' + 'H' * (len(chunk) // 2), chunk)
        chains = defaultdict(list)
        output = bytearray()
        bit = 0
        flag = 0
        def emit(literal, raw):
            nonlocal bit, flag
            if bit == 0:
                flag = len(output)
                output.extend(b'\0\0')
            if literal:
                bits = struct.unpack_from('<H', output, flag)[0] | (1 << bit)
                struct.pack_into('<H', output, flag, bits)
            output.extend(raw)
            bit = (bit + 1) % 16
        i = 0
        while i < len(words):
            length, distance = 0, 0
            key = words[i:i + 2]
            for candidate in reversed(chains[key][-48:]):
                if i - candidate > 4095:
                    break
                n = 0
                while n < 17 and i + n < len(words) and words[candidate + n] == words[i + n]:
                    n += 1
                if n > length:
                    length, distance = n, i - candidate
            if length >= 2:
                emit(False, bytes((distance & 255, ((length - 2) << 4) | (distance >> 8))))
            else:
                length = 1
                emit(True, struct.pack('<H', words[i]))
            for j in range(i, i + length):
                chains[words[j:j + 2]].append(j)
            i += length
        emit(False, b'\0\0')
        payload += struct.pack('<H',len(output)) + output if len(output) <= 65535 else b'\0\0' + chunk
    header = bytearray(template)
    struct.pack_into('<IIII', header, 8, len(payload), len(data), 0, 32)
    return bytes(header) + payload


def convert_pair(raw, image, rec, rows, library, baseline_rows, *, global_chars=None):
    font, texture = Rmd(raw), FontTexture(image)
    if not font.atlas_w and not (texture.palette[:,3] == 255).any():
        colors = bytearray(image)
        struct.pack_into('<H', colors, 0xe0 + 30, 0xffff)
        image = bytes(colors)
        texture = FontTexture(image)
    global_count = len(global_chars) if global_chars is not None else 297
    old = glyphs(font, texture, global_count=global_count) if font.atlas_w else []
    draw_cell = 12 if font.cell == 14 else font.cell
    globals_ = global_chars or (GLOBAL_CHARS_16 if font.cell == 16 else GLOBAL_CHARS)
    globals_by_char = {ch: n + 1 for n, ch in reversed(list(enumerate(globals_)))}
    selected = {row['mid']: row for row in rows if row['uid']}
    keep = {row['mid']: row for row in rows if not row['uid']}
    messages = list(font.messages())
    need(len(messages) == len(rows), f'message count differs {rec["source"]}')
    original = {mid: list(font.tokens(off)) for mid, off, _, _ in messages}
    alpha_tiles = {}
    for mid in keep:
        for t in original[mid]:
            if t[0] == 'g' and t[1] >= 301:
                index = t[1] - 301
                alpha_tiles[('old', index)] = np.asarray(old[index]['bitmap']).copy()
    chars = sorted({c for row in selected.values() for c in CONTROL.sub('', library[row['uid']])
                    if c not in globals_by_char})
    for char in chars:
        alpha_tiles[('new', char)] = bitmap(draw_cell, char)
    # Preserve pixels from approved sample strings when they are present in this source.
    for mid, text in (baseline_rows.get(rec['source'], {}) if font.cell != 14 else {}).items():
        if mid not in selected:
            continue
        visible = [c for c in text if c != '\n']
        codepoints = [t[1] for t in original[mid] if t[0] == 'g']
        need(len(visible) == len(codepoints), 'approved baseline no longer matches')
        for ch, code in zip(visible, codepoints):
            if ('new', ch) in alpha_tiles and code >= 301:
                alpha_tiles['new', ch] = np.asarray(old[code - 301]['bitmap']).copy()

    native_advances = {}
    if NATIVE_PIXEL_FIX and font.cell in (8, 10, 12, 14):
        for key, tile in list(alpha_tiles.items()):
            if key[0] != 'new':
                continue
            h, w = tile.shape
            need(h <= font.cell and w <= font.cell, f'native pixel canvas exceeds render cell: {rec["source"]} {key}')
            left, top = (font.cell - w) // 2, (font.cell - h) // 2
            padded = np.zeros((font.cell, font.cell), np.uint8)
            padded[top:top + h, left:left + w] = tile
            need(np.array_equal(padded[top:top + h, left:left + w], tile), 'native pixels changed during padding')
            alpha_tiles[key] = padded
            native_advances[key] = max(draw_cell, w) + 1

    # Keep each native cell's side bearings so adjacent strokes remain separated.
    sizes = sorted(((w, h) for w in (64, 128, 256, 512) for h in (16, 32, 64, 128, 256, 512)),
                   key=lambda pair: (max(pair[0] * pair[1], texture.width * texture.height),
                                     pair != (texture.width, texture.height), pair[0] * pair[1], pair[0]))
    placement = None
    for width, height in sizes:
        if rec['source'] == 'ins/59004/s167/1' and (width,height) != (256,256):
            continue
        if width * height < texture.width * texture.height:
            continue
        placement = layout(alpha_tiles, width, height)
        if placement is not None:
            break
    need(placement is not None, f'{rec["source"]}: glyphs exceed 512 square atlas ({len(chars)} Chinese/literal chars)')
    blank = int(np.flatnonzero(texture.palette[:, 3] == 0)[0])
    opaque = int(np.argmax(texture.palette[:, 3]))
    need(texture.palette[opaque, 3] == 255, 'no solid ink')
    indices = np.full((height, width), blank, np.uint8)
    codes, records = {}, []
    for key, rect in placement.items():
        x, y, x1, y1 = rect
        tile = alpha_tiles[key]
        # Binary ink keeps full strokes while using the original transparent/white CLUT indices.
        pix = np.where(tile >= 128, opaque, blank).astype(np.uint8)
        if key[0] == 'old':
            distances = np.abs(tile.astype(np.int16)[..., None] - texture.palette[:, 3].astype(np.int16))
            pix = distances.argmin(2).astype(np.uint8)
        indices[y:y1, x:x1] = pix
        codes[key] = 301 + len(records)
        advance, category = x1 - x, y1 - y
        if FONT_METRICS_FIX:
            if key[0] == 'old':
                advance, category = raw[font.glyph_table + key[1] * 20:font.glyph_table + key[1] * 20 + 2]
            else:
                advance, category = max(font.cell, x1 - x) + 1, 15
                if key in native_advances:
                    advance = native_advances[key]
        records.append(struct.pack('<BBH4f', advance, category, 0, x / width, y / height, x1 / width, y1 / height))
    new_image = resized_texture(texture, indices)
    if not font.atlas_w:
        # The image UUID is referenced by the buffer address record in the same RMDT.
        # New local textures receive a unique pair, retaining the original linking relationship.
        need(new_image[0x50:0x60] == new_image[0x190:0x1a0], 'texture buffer ID link differs')
        new_image = bytearray(new_image)
        texture_id = hashlib.sha256(rec['source'].encode() + b'/texture').digest()[:16]
        new_image[0x50:0x60] = texture_id
        new_image[0x190:0x1a0] = texture_id
        new_image[0x130:0x140] = hashlib.sha256(rec['source'].encode() + b'/buffer').digest()[:16]
        new_image = bytes(new_image)
    text_blob = bytearray()
    header = bytearray(raw[:font.text_base])
    expected = {}
    for table, (mid, offset, _, _) in sorted(enumerate(messages), key=lambda p: p[1][1]):
        if mid in selected:
            translated = library[selected[mid]['uid']]
            seq = []
            for unit in UNIT.findall(translated):
                if CONTROL.fullmatch(unit):
                    num = 0 if unit == '[n]' else 6 if unit == '[p]' else int(unit[4:unit.index(':')])
                    params = bytes.fromhex(unit.partition(':')[2][:-1]) if ':' in unit else b''
                    seq.append(('ctl', num, params))
                else:
                    seq.append(('g', globals_by_char[unit] if unit in globals_by_char else codes['new', unit]))
            need([t for t in seq if t[0] == 'ctl'] == [t for t in original[mid] if t[0] == 'ctl' and t[1] not in (16, 17)],
                 f'control mismatch {rec["source"]} {mid}')
            # Original plain line pitch follows the tested 14/10 px consumers.
            line_count = translated.count('[n]') + translated.count('[p]')
            if not translated.endswith('[p]'):
                line_count += 1
            struct.pack_into('<ff', header, font.msg_table + table * 16 + 8, 0.0,
                             float(line_count * (font.cell - (1 if font.cell in (10, 12) else 2))))
            expected[mid] = translated
        else:
            seq = [('g', codes['old', t[1] - 301]) if t[0] == 'g' and t[1] >= 301 else t for t in original[mid]]
        struct.pack_into('<I', header, font.msg_table + table * 16 + 4, len(text_blob))
        text_blob += encode_tokens(seq)
    text_blob.extend(bytes(align(len(text_blob), 128) - len(text_blob)))
    glyph_start = len(header) + len(text_blob)
    count = len(records) + global_count
    out = header + text_blob + b''.join(records) + bytes(global_count * 20)
    out.extend(bytes(align(count * 20, 128) - count * 20))
    for pos in (4, 12):
        struct.pack_into('<I', out, pos, len(out))
    for field, value in {2: glyph_start - 16, 3: len(out) - 16, 4: len(out) - 16, 5: count,
                         6: len(new_image), 7: align(len(new_image), 128), 14: len(new_image), 16: width, 17: height}.items():
        struct.pack_into('<I', out, 0x30 + field * 4, value)
    inverse = {v: k for k, v in codes.items()}
    check = Rmd(bytes(out))
    ng = glyphs(check, FontTexture(new_image), global_count=global_count)
    for mid, offset, _, _ in check.messages():
        seq = list(check.tokens(offset))
        if mid in selected:
            text = ''.join((inverse[t[1]][1] if t[1] >= 301 else globals_[t[1] - 1]) if t[0] == 'g' else
                           '[n]' if t[1] == 0 else '[p]' if t[1] == 6 else f'[ctl{t[1]}:{t[2].hex()}]' for t in seq)
            need(text == expected[mid], f'text readback differs {mid}')
        else:
            restored = [('g', inverse[t[1]][1] + 301) if t[0] == 'g' and t[1] >= 301 else t for t in seq]
            need(restored == original[mid], 'untranslated text changed')
    for key, code in codes.items():
        got = np.asarray(ng[code - 301]['bitmap'])
        target = alpha_tiles[key]
        need(np.array_equal(got, target) if key[0] == 'old' else np.array_equal(got >= 128, target >= 128),
             'glyph readback differs')
    native_checks = 0
    for key, advance in native_advances.items():
        g = ng[codes[key] - 301]
        need(g['bitmap'].size == (font.cell, font.cell) and g['advance'] == advance, 'native glyph sampling or advance mismatch')
        native_checks += 1
    return bytes(out), new_image, {'source': rec['source'], 'messages': len(selected), 'chars': len(codes),
                                  'cell': font.cell, 'old_atlas': [texture.width, texture.height],
                                  'atlas': [width, height], 'old_raw_texture': len(image), 'raw_texture': len(new_image),
                                  'native_pixel_glyphs_checked': native_checks}


def main():
    global WORK, FONT_METRICS_FIX, NATIVE_PIXEL_FIX
    parser = argparse.ArgumentParser()
    parser.add_argument('--retry', action='store_true')
    parser.add_argument('--revision', choices=('v003', 'v004', 'v005'), default='v003')
    args = parser.parse_args()
    WORK = ROOT / ('work/full_' + args.revision)
    FONT_METRICS_FIX = args.revision in ('v004', 'v005')
    NATIVE_PIXEL_FIX = args.revision == 'v005'
    WORK.mkdir(exist_ok=True, parents=True)
    lib = {r['id']: r['zh'] for r in read_lines(OUT / 'translation_memory.jsonl')}
    by_source = defaultdict(list)
    for row in read_lines(OUT / 'occurrences.jsonl'):
        by_source[row['source']].append(row)
    resources = {r['source']: r for r in read_lines(OUT / 'resources.jsonl') if any(x['uid'] for x in by_source[r['source']])}
    baselines = defaultdict(dict)
    for row in read_json(ROOT / 'text/early_v002.json') + [r for r in read_json(ROOT / 'text/sample_v001.json') if r['sample_enabled']]:
        baselines[row['source'].replace('_', '/')][row['message_id']] = row['zh']
    cache, reports, failures, touched = {}, [], [], set()
    retry = None
    previous_patches = []
    if args.retry:
        retry = {r['member'] for r in read_json(WORK / 'failures.json')}
        reports = [r for r in read_json(WORK / 'resource_report.json') if '/'.join(r['source'].split('/')[:2]) not in retry]
        touched = {r['source'] for r in reports}
        previous_patches = [r for r in read_json(WORK / 'patches.json') if ('ins/' if '_ins.cpk' in r['path'] else 'main/') + r['member'] not in retry]

    def container(data, source):
        need(data[:8] == b'MRON3.00', 'invalid MRON')
        count = struct.unpack_from('<I', data, 8)[0]
        entries = [struct.unpack_from('<4sIII', data, 32 + i * 32) for i in range(count)]
        positions = sorted(set(e[3] for e in entries))
        ends = dict(zip(positions, positions[1:] + [len(data)]))
        payloads = {}
        for i, (_, _, size, start) in enumerate(entries):
            end = ends[start]
            length = 32 + struct.unpack_from('<I', data, start + 8)[0] if data[start:start + 3] == b'SLZ' else size
            if start + length > end:
                length = end - start
            if any(data[start + length:end]):
                length = end - start
            payloads[i] = data[start:start + length]
        replacements = {}
        def unpack(index):
            b = payloads[index]
            return slz.decompress(b) if b[:3] == b'SLZ' else b
        for index, (tag, ident, _, start) in enumerate(entries):
            name = f'{source}/{index}'
            if name in resources:
                rec = resources[name]
                texture_ids = [i for i, e in enumerate(entries) if e[:2] == (b'TDMR', ident)]
                raw = unpack(index)
                fr = Rmd(raw)
                if not fr.atlas_w:
                    if texture_ids:
                        image = unpack(texture_ids[0])
                        need(all(unpack(i) == image for i in texture_ids), 'ambiguous empty font texture')
                    else:
                        template_path = ROOT / 'work/font_probe_v001/ins_1047_2.rmdt'
                        image = template_path.read_bytes()
                        ident_bytes = struct.pack('<I', ident)
                        image = image[:0x20] + ident_bytes + image[0x24:0xa8] + ident_bytes + image[0xac:]
                else:
                    texture_ids = [i for i in texture_ids if
                                   (FontTexture(unpack(i)).width, FontTexture(unpack(i)).height) == (fr.atlas_w, fr.atlas_h)]
                    need(texture_ids, f'font has no matching texture {name}')
                    tex = texture_ids[0]
                    need(all(unpack(i) == unpack(tex) for i in texture_ids), 'ambiguous texture')
                    image = unpack(tex)
                cachekey = (sha(raw), sha(image), tuple((r['mid'], lib.get(r['uid'])) for r in by_source[name]))
                if cachekey not in cache:
                    cache[cachekey] = convert_pair(raw, image, rec, by_source[name], lib, baselines)
                newr, newt, report = cache[cachekey]
                report = {**report, 'source': name, 'rmd_sha256':sha(newr), 'texture_sha256':sha(newt),
                          'draw_size':12 if fr.cell == 14 else fr.cell}
                if not texture_ids:
                    tex = len(entries)
                    entries.append((b'TDMR', ident, len(newt), len(data)))
                    texture_ids = [tex]
                    payloads[tex] = payloads[index][:32]
                    report['added_texture'] = True
                for entry, content in [(index, newr)] + [(t, newt) for t in texture_ids]:
                    template = payloads[entry][:32]
                    need(template[:3] == b'SLZ', f'unexpected font compression {name}')
                    packed = compress_words(content, template) if template[3] == 3 else compress(content, template)
                    need(slz.decompress(packed) == content and decode_slz(packed)[0] == content, 'SLZ readback failed')
                    if entry != index:
                        report['packed_texture'] = len(packed)
                        report['old_packed_texture'] = len(payloads[entry])
                    replacements[entry] = content, packed
                reports.append(report)
                touched.add(name)
            elif tag == b'KEES' or payloads[index][:8] == b'MRON3.00':
                nested = unpack(index)
                if nested[:8] == b'MRON3.00':
                    new = container(nested, name)
                    if new != nested:
                        need(payloads[index][:3] != b'SLZ', 'compressed nested MRON requires native writer')
                        replacements[index] = new, new
        if not replacements:
            return data
        old_count = count
        count = len(entries)
        header = bytearray(data[:32 + old_count * 32])
        for tag, ident, size, offset in entries[old_count:]:
            header += struct.pack('<4sIII', tag, ident, size, offset) + bytes(16)
        struct.pack_into('<I', header, 8, count)
        out = header
        packed_offsets = {}
        for index in sorted(range(count), key=lambda i: entries[i][3]):
            out.extend(bytes(align(len(out), 16) - len(out)))
            raw, packed = replacements.get(index, (None, payloads[index]))
            alias = (entries[index][3], sha(packed))
            offset = packed_offsets.get(alias, len(out))
            struct.pack_into('<II', out, 32 + index * 32 + 8, len(raw) if raw is not None else entries[index][2], offset)
            if alias not in packed_offsets:
                packed_offsets[alias] = offset
                out += packed
        needed = align(len(out), 16)
        # Keep SeekFile sector addresses fixed; ordinary CPK members can grow through ITOC sizes.
        if '/s' in source:
            need(needed <= len(data), f'{source}: MRON needs {needed}, old span {len(data)}')
        out.extend(bytes(max(len(data), needed) - len(out)))
        for i in range(count):
            start = struct.unpack_from('<I', out, 32 + i * 32 + 12)[0]
            expected = replacements[i][1] if i in replacements else payloads[i]
            need(out[start:start + len(expected)] == expected, 'MRON payload lost')
        return bytes(out)

    patches = previous_patches
    with BASE.open('rb') as f:
        files, _ = snapshot(f, BASE.stat().st_size)
        targets = {src.split('/')[0] + '/' + src.split('/')[1] for src in resources}
        for path, record in files.items():
            if not path.endswith('.cpk'):
                continue
            kind = 'ins' if '_ins.cpk' in path else 'main'
            archive = Archive(f, dict(path=path, lba=record.lba, size=record.size))
            for member, info in archive.members.items():
                source = f'{kind}/{member}'
                if source not in targets:
                    continue
                if retry is not None and source not in retry:
                    continue
                data = archive.extract(member)
                try:
                    if data[:8] == b'MRON3.00':
                        result = container(data, source)
                    else:
                        need(data.startswith(b'SeekFile ver1.0 '), 'unexpected outer container')
                        result = bytearray(data)
                        starts = [m.start() for m in re.finditer(rb'MRON3\.00', data) if m.start() % 2048 == 0]
                        for begin, end in zip(starts, starts[1:] + [len(data)]):
                            result[begin:end] = container(data[begin:end], f'{source}/s{begin // 2048}')
                        result = bytes(result)
                    need(not info['compressed'], 'outer CPK member requires compression')
                    dst = WORK / f'{kind}_{member}.mron'
                    dst.write_bytes(result)
                    patches.append({'path': path, 'member': member, 'file': str(dst), 'start': archive.base + info['offset'],
                                    'size': len(result), 'old_size':len(data), 'sha256': sha(result), 'before_sha256': sha(data)})
                except (ValueError, AssertionError) as exc:
                    failures.append({'member': source, 'error': str(exc)})
                    if len(failures) <= 12:
                        print('FAIL', source, str(exc), flush=True)
                if (len(patches) + len(failures)) % 100 == 0:
                    print('members',len(patches),'failures',len(failures),'fonts',len(reports),flush=True)
    write_json(WORK / 'resource_report.json', reports)
    write_json(WORK / 'patches.json', patches)
    write_json(WORK / 'failures.json', failures)
    write_json(WORK / 'coverage.json', {'expected_fonts':len(resources), 'processed_fonts': len(touched),
                                      'missing_fonts':sorted(set(resources)-touched), 'failed_members':len(failures),
                                      'image_size_exceeded':[r for r in reports if r['packed_texture']>r['old_packed_texture']]})
    print('FINAL',len(patches),len(failures),len(touched),flush=True)


if __name__ == '__main__':
    main()
