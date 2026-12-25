"""Test larger native W RMDT atlases with the accepted title and shop text."""
import hashlib
import json
import struct
import sys

import numpy as np
import pycdlib

from build_w_relocation_probe import CHUNK, patched_chunk
from w_font import ROOT, INV, FontTexture, LOCAL_BASE, Rmd, encode_tokens, glyphs, need, text_preview
from w_slz_opt import compress
from w_iso9660 import owners, snapshot

sys.path.insert(0, str(INV))
from probe_resources import Archive
from probe_slz import decode_slz
import slz

SOURCE = ROOT / 'experiments/font_relocation_r01/NPJH50618_v002_reloc_ins_r01.iso'
SOURCE_SHA = '48b032dfcd814e4f73047d490b439e76acc674f734e2521364297a6a5159d16b'
DEST = ROOT / 'experiments/font_growth_r02'
MAIN = '/PSP_GAME/USRDIR/DA2File_psp.cpk'
INS = '/PSP_GAME/USRDIR/DA2File_psp_ins.cpk'
INSTALL = '/PSP_GAME/INSDIR/INSDATA.DNS'
TARGETS = {
    (MAIN, '1100'): {'main_1100_12': (11, 12, {33200, 33201, 33202, 33203})},
    (INS, '49080'): {'ins_49080_2': (1, 2, {55751})},
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def align(size, boundary):
    return (size + boundary - 1) // boundary * boundary


def resized_texture(texture, indices):
    height, width = indices.shape
    old_width, old_height = texture.width, texture.height
    need(width <= 512 and height <= 512, 'PSP texture bounds exceeded')
    need((width & (width - 1)) == (height & (height - 1)) == 0, 'atlas is not power of two')
    old_pixels = old_width * old_height // 2
    pixels = width * height // 2
    header = bytearray(texture.data[:0x250])
    for offset, old, new in ((0x38, old_width, width), (0x3a, old_height, height), (0x44, old_height, height),
                             (0x42, old_width // 2, width // 2)):
        need(struct.unpack_from('<H', header, offset)[0] == old, f'RMDT dimension field differs at {offset:#x}')
        struct.pack_into('<H', header, offset, new)
    for offset, extra in ((0x4c, 0), (0x104, 0x150), (0x160, 0), (0x1a0, 0)):
        need(struct.unpack_from('<I', header, offset)[0] == old_pixels + extra,
             f'RMDT length field differs at {offset:#x}')
        struct.pack_into('<I', header, offset, pixels + extra)
    need(struct.unpack_from('<H', header, 0x40)[0] == 1
         and struct.unpack_from('<I', header, 0x48)[0] == old_width // 2, 'RMDT row pitch differs')
    struct.pack_into('<I', header, 0x48, width // 2)
    return bytes(header) + (indices[:, ::2] | (indices[:, 1::2] << 4)).tobytes()


def extend_font(raw_rmd, raw_rmdt, labels, expected_text):
    font, texture = Rmd(raw_rmd), FontTexture(raw_rmdt)
    original = glyphs(font, texture)
    messages = list(font.messages())
    tokens = {mid: list(font.tokens(off)) for mid, off, _, _ in messages}
    need(len(tokens) == len(messages) and expected_text.keys() <= tokens.keys(), 'unexpected message IDs')
    moved = sorted({t[1] - LOCAL_BASE for mid in expected_text for t in tokens[mid] if t[0] == 'g'})
    need(set(moved) == set(labels), 'unexpected text/glyph mapping in approved sample')
    need(not any(t[0] == 'g' and t[1] - LOCAL_BASE in moved
                 for mid, seq in tokens.items() if mid not in expected_text for t in seq), 'old glyph still in use')

    width, old_height = texture.width, texture.height
    height = old_height * 2
    columns = width // font.cell
    blank = int(np.bincount(texture.indices[texture.palette[texture.indices, 3] == 0], minlength=16).argmax())
    need(texture.palette[blank, 3] == 0, 'no transparent index')
    indices = np.full((height, width), blank, dtype=np.uint8)
    indices[:old_height] = texture.indices
    unmoved_pixels = np.zeros_like(texture.indices, dtype=bool)
    for g in original:
        if g['index'] not in moved:
            x0, y0, x1, y1 = g['rect']
            unmoved_pixels[y0:y1, x0:x1] = True

    records, appended = [], []
    mapping = {}
    positions = []
    for g in original:
        i = g['index']
        start = font.glyph_table + i * 20
        metric = raw_rmd[start:start + 4]
        x0, y0, x1, y1 = g['rect']
        records.append(metric + struct.pack('<4f', x0 / width, y0 / height, x1 / width, y1 / height))
        if i not in moved:
            continue
        need(not unmoved_pixels[y0:y1, x0:x1].any(), 'moved glyph intersects an old glyph in use')
        nx = len(appended) % columns * font.cell
        ny = old_height + len(appended) // columns * font.cell
        ex, ey = nx + x1 - x0, ny + y1 - y0
        need(ex <= width and ey <= height, 'new texture cell outside atlas')
        indices[ny:ey, nx:ex] = texture.indices[y0:y1, x0:x1]
        indices[y0:y1, x0:x1] = blank
        j = len(original) + len(appended)
        need(j + LOCAL_BASE < 1 << 14, 'glyph code reaches control range')
        mapping[i + LOCAL_BASE] = j + LOCAL_BASE
        appended.append(metric + struct.pack('<4f', nx / width, ny / height, ex / width, ey / height))
        positions.append({'character': labels[i], 'old_code': i + LOCAL_BASE, 'new_code': j + LOCAL_BASE,
                          'old_rect': [x0, y0, x1, y1], 'new_rect': [nx, ny, ex, ey],
                          'bitmap_sha256': sha(g['bitmap'].tobytes())})

    reserved = raw_rmd[font.glyph_table + len(original) * 20:]
    need(font.glyph_count == len(original) + 297 and not any(reserved), 'unexpected reserved glyph data')
    count = font.glyph_count + len(appended)
    image = resized_texture(texture, indices)
    out = bytearray(raw_rmd[:font.glyph_table] + b''.join(records + appended) + bytes(297 * 20))
    out.extend(bytes(align(count * 20, 128) - count * 20))
    for field in (4, 12):
        struct.pack_into('<I', out, field, len(out))
    for index, value in {3: len(out) - 16, 4: len(out) - 16, 5: count, 6: len(image), 7: align(len(image), 128),
                         14: len(image), 16: width, 17: height}.items():
        struct.pack_into('<I', out, 0x30 + index * 4, value)
    names = {new - LOCAL_BASE: labels[old - LOCAL_BASE] for old, new in mapping.items()}
    for mid, off, _, _ in messages:
        if mid not in expected_text:
            continue
        sequence = tokens[mid]
        encoded = encode_tokens([('g', mapping[t[1]]) if t[0] == 'g' else t for t in sequence])
        before = encode_tokens(sequence)
        start = font.text_base + off
        need(len(encoded) == len(before) and raw_rmd[start:start + len(before)] == before, 'message slot differs')
        out[start:start + len(encoded)] = encoded

    result = Rmd(bytes(out))
    new_texture = FontTexture(image)
    need(np.array_equal(new_texture.palette, texture.palette) and
         np.array_equal(new_texture.indices[:old_height][unmoved_pixels], texture.indices[unmoved_pixels]),
         'palette or unselected glyph indices differ')
    decoded = glyphs(result, new_texture)
    need(list(result.messages()) == messages and len(decoded) == len(original) + len(moved), 'message/glyph tables differ')
    for mid, off, _, _ in messages:
        seq = list(result.tokens(off))
        if mid not in expected_text:
            need(seq == tokens[mid], f'unrelated message {mid} changed')
            continue
        text = text_preview(result, off, names)
        need(text == expected_text[mid], f'visible text {mid} differs: {text}')
        need([t for t in seq if t[0] == 'ctl'] == [t for t in tokens[mid] if t[0] == 'ctl'], 'controls changed')
    for i, old in enumerate(original):
        new = decoded[mapping[i + LOCAL_BASE] - LOCAL_BASE] if i in moved else decoded[i]
        need(new['advance'] == old['advance'] and new['key'] == old['key'], 'glyph pixels or advance changed')
        if i in moved:
            need(decoded[i]['bitmap'].getbbox() is None, 'old tile is still visible')
            need(new['rect'][1] >= old_height, 'new glyph outside appended rows')
    return bytes(out), image, {'old_atlas': [width, old_height], 'new_atlas': [width, height], 'cell': font.cell,
                               'old_glyph_count': font.glyph_count, 'new_glyph_count': count, 'glyphs': positions,
                               'messages': expected_text, 'unchanged_messages': len(messages) - len(expected_text),
                               'extra_indexed_pixels_bytes': len(image) - len(raw_rmdt),
                               'extra_rmd_bytes': len(out) - len(raw_rmd)}


def member_plan(source, target_groups, original_reports, approved, texture_limits):
    count = struct.unpack_from('<I', source, 8)[0]
    entries = [struct.unpack_from('<4sIII', source, 32 + i * 32) for i in range(count)]
    boundaries = sorted(e[3] for e in entries) + [len(source)]
    end = dict(zip(boundaries, boundaries[1:]))
    replacements, reports = {}, []
    for name, (tex_entry, font_entry, message_ids) in target_groups.items():
        font_start, tex_start = entries[font_entry][3], entries[tex_entry][3]
        need(entries[font_entry][:2] == (b'-DMR', entries[tex_entry][1]) and entries[tex_entry][0] == b'TDMR',
             'wrong RMD/RMDT pairing')
        font, texture = slz.decompress(source, font_start), slz.decompress(source, tex_start)
        expected = {mid: approved[mid]['zh'].replace('\n', '[n]') + ('[p]' if mid == 55751 else '')
                    for mid in message_ids}
        labels = {v: k for k, v in original_reports[name]['chars'].items()}
        new_font, new_texture, report = extend_font(font, texture, labels, expected)
        packed_font = compress(new_font, source[font_start:font_start + 32])
        packed_texture = compress(new_texture, source[tex_start:tex_start + 32])
        limit = texture_limits[name]
        need(len(packed_texture) <= limit, f'{name}: texture exceeds the original compressed length')
        report['resource'] = name
        report['texture_original_disk_bytes'] = limit
        report['entries'] = {}
        for index, data, packed in ((tex_entry, new_texture, packed_texture), (font_entry, new_font, packed_font)):
            offset = entries[index][3]
            need(slz.decompress(packed) == decode_slz(packed)[0] == data, 'native SLZ readback differs')
            old_packed = 32 + struct.unpack_from('<I', source, offset + 8)[0]
            replacements[index] = (data, packed)
            report['entries'][index] = {'old_offset': offset, 'old_packed': old_packed, 'packed': len(packed),
                                        'old_raw': entries[index][2], 'raw': len(data), 'sha256': sha(data)}
        reports.append(report)

    groups = []
    previous = None
    for i in sorted(replacements, key=lambda i: entries[i][3]):
        offset = entries[i][3]
        if previous is None or end[entries[previous][3]] != offset:
            groups.append([])
        groups[-1].append(i)
        previous = i
    slots = []
    for group in groups:
        start, stop = entries[group[0]][3], end[entries[group[-1]][3]]
        needed = sum(align(len(replacements[i][1]), 16) for i in group)
        slots.append({'entries': group, 'span': [start, stop], 'available': stop - start, 'needed': needed})
    return entries, replacements, reports, slots


def repack_member(source, entries, replacements, slots):
    real_order = sorted(range(len(entries)), key=lambda i: entries[i][3])
    offsets = [entries[i][3] for i in real_order] + [len(source)]
    need(len(set(offsets)) == len(offsets), 'MRON entries share offsets')
    payloads = {}
    for index, start, end in zip(real_order, offsets, offsets[1:]):
        size = entries[index][2]
        if source[start:start + 3] == b'SLZ':
            packed_size, raw_size = struct.unpack_from('<II', source, start + 8)
            need(size == raw_size, 'MRON and original SLZ raw length disagree')
            size = packed_size + 32
        need(start + size <= end, 'MRON payload exceeds original span')
        payloads[index] = source[start:start + size]

    out = bytearray(source)
    shifted = {}
    for slot in slots:
        group = list(slot['entries'])
        start, stop = slot['span']
        needed = slot['needed']
        next_pos = real_order.index(group[-1]) + 1
        while needed > stop - start and next_pos < len(real_order):
            index = real_order[next_pos]
            need(index not in replacements, 'cannot merge another edited group')
            need(not any(source[offsets[next_pos] + len(payloads[index]):offsets[next_pos + 1]]),
                 'cannot consume nonzero MRON padding')
            group.append(index)
            needed += align(len(payloads[index]), 16)
            next_pos += 1
            stop = offsets[next_pos]
        need(needed <= stop - start, 'modified MRON exceeds its original member size')
        out[start:stop] = bytes(stop - start)
        pos = start
        for index in group:
            raw, packed = replacements[index] if index in replacements else (None, payloads[index])
            if raw is not None:
                struct.pack_into('<I', out, 32 + index * 32 + 8, len(raw))
            struct.pack_into('<I', out, 32 + index * 32 + 12, pos)
            out[pos:pos + len(packed)] = packed
            shifted[index] = pos
            pos += align(len(packed), 16)

    ends = [shifted.get(i, entries[i][3]) for i in real_order] + [len(out)]
    for index, start, end in zip(real_order, ends, ends[1:]):
        tag, ident, raw_size, pos = struct.unpack_from('<4sIII', out, 32 + index * 32)
        need((tag, ident) == entries[index][:2] and pos == start < end and pos % 16 == 0, 'MRON directory differs')
        if index in replacements:
            raw, packed = replacements[index]
            need(raw_size == len(raw) and pos + len(packed) <= end and slz.decompress(out, pos) == raw,
                 'repacked font resource differs')
        else:
            packed = payloads[index]
            need(raw_size == entries[index][2] and pos + len(packed) <= end and out[pos:pos + len(packed)] == packed,
                 'unrelated MRON resource changed')
            if index not in shifted:
                need(out[pos:end] == source[pos:end] and out[32 + index * 32:64 + index * 32] ==
                     source[32 + index * 32:64 + index * 32], 'unrelated MRON record or padding changed')
    return bytes(out), shifted


def make_patches():
    original_reports = {r['name']: r for r in json.loads((ROOT / 'work/sample_v002/resource_report.json').read_text(encoding='utf8'))}
    approved = {r['message_id']: r for r in json.loads((ROOT / 'text/early_v002.json').read_text(encoding='utf8'))}
    texture_limits = {r['name']: r['old_packed'] for r in json.loads(
        (ROOT / 'work/sample_v002/compression_report.json').read_text(encoding='utf8')) if r['ext'] == 'rmdt'}
    patches, receipts = [], []
    with SOURCE.open('rb') as stream:
        files, occupied = snapshot(stream, SOURCE.stat().st_size)
        need(INSTALL not in files and files[INS].lba == 58240, 'source is not the approved relocated layout')
        for (path, member), groups in TARGETS.items():
            loc = files[path]
            archive = Archive(stream, {'path': path, 'lba': loc.lba, 'size': loc.size})
            data = archive.extract(member)
            entries, replacements, reports, slots = member_plan(data, groups, original_reports, approved, texture_limits)
            result, shifted = repack_member(data, entries, replacements, slots)
            info = archive.members[member]
            need(not info['compressed'] and len(result) == info['stored_size'], 'member size or type changed')
            start = archive.base + info['offset']
            stop = start + len(result)
            need(owners(occupied, (start, stop)) == [path], 'physical member is not exclusive to its CPK')
            for item in reports:
                for index, entry in item['entries'].items():
                    entry['offset'] = shifted[index]
                    entry['iso_offset'] = start + shifted[index]
            receipts.append({'archive': path, 'archive_lba': loc.lba, 'member': member, 'iso_span': [start, stop],
                             'sha256': sha(result), 'original_sha256': sha(data), 'resources': reports,
                             'unchanged_entries': len(entries) - len(replacements),
                             'moved_unchanged_entries': {i: pos for i, pos in shifted.items()
                                                         if i not in replacements and pos != entries[i][3]}})
            patches.append({'kind': 'literal', 'start': start, 'end': stop, 'data': result})
    patches.sort(key=lambda p: p['start'])
    need(all(a['end'] <= b['start'] for a, b in zip(patches, patches[1:])), 'ISO patch ranges overlap')
    return patches, receipts


def build():
    DEST.mkdir(parents=True, exist_ok=True)
    target = DEST / 'NPJH50618_v002_font_growth_r02.iso'
    partial = target.with_suffix('.iso.partial')
    audit = target.with_suffix('.json')
    need(not any(path.exists() for path in (target, partial, audit)), 'refusing to overwrite a test build')
    patches, receipts = make_patches()
    source_hash = hashlib.sha256()
    written_hash = hashlib.sha256()
    size = 0
    with SOURCE.open('rb') as src, partial.open('xb') as dst:
        while old := src.read(CHUNK):
            source_hash.update(old)
            data = patched_chunk(old, size, patches, None)
            dst.write(data)
            written_hash.update(data)
            size += len(data)
    need(source_hash.hexdigest() == SOURCE_SHA and size == SOURCE.stat().st_size, 'approved base differs')

    read_hash = hashlib.sha256()
    position = 0
    with SOURCE.open('rb') as src, partial.open('rb') as dst:
        while old := src.read(CHUNK):
            new = dst.read(len(old))
            need(new == patched_chunk(old, position, patches, None), 'full ISO readback differs')
            read_hash.update(new)
            position += len(old)
        need(not dst.read(1) and read_hash.digest() == written_hash.digest(), 'ISO size/hash differs')
        before, _ = snapshot(src, size)
        after, _ = snapshot(dst, size)
        need(before == after, 'ISO directory differs')
        for item in receipts:
            path = item['archive']
            loc = after[path]
            record = {'path': path, 'lba': loc.lba, 'size': loc.size}
            b = Archive(src, record)
            a = Archive(dst, record)
            need(a.info == b.info and a.members == b.members and a.packets == b.packets, 'CPK directory differs')
            member = a.extract(item['member'])
            need(sha(member) == item['sha256'], 'CPK readback differs')
            for pair in item['resources']:
                for index, entry in pair['entries'].items():
                    size_in_mron, offset = struct.unpack_from('<II', member, 32 + index * 32 + 8)
                    raw = slz.decompress(member, offset)
                    need(size_in_mron == len(raw) and offset == entry['offset'] and sha(raw) == entry['sha256'],
                         'final RMD/RMDT bytes differ')

    independent = pycdlib.PyCdlib()
    independent.open(str(partial))
    try:
        for path in (MAIN, INS):
            record = independent.get_record(iso_path=path)
            need(record.extent_location() == after[path].lba and record.data_length == after[path].size,
                 'independent ISO reader disagrees')
    finally:
        independent.close()

    report = {'iso': str(target), 'sha256': read_hash.hexdigest(), 'size': size, 'source': str(SOURCE),
              'source_sha256': SOURCE_SHA, 'members': receipts, 'iso_layout_and_cpk_indexes_identical': True,
              'two_iso_readers_agree': True, 'full_iso_diff_within_target_members': True,
              'old_moved_glyph_tiles_blank': True, 'old_and_new_glyph_pixels_and_advance_equal': True,
              'offline_verified': True, 'runtime_passed': False}
    partial.rename(target)
    audit.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(json.dumps({k: report[k] for k in ('iso', 'sha256', 'size', 'offline_verified', 'runtime_passed')}, ensure_ascii=False))


if __name__ == '__main__':
    build()
