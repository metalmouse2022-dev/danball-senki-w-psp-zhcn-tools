"""Extract W text with physical provenance. Opens the original ISO read-only."""
from collections import Counter, defaultdict
import hashlib
import json
import re
import struct
import sys
import time

from w_font import ROOT, INV, Rmd, FontTexture, glyph_key, encode_tokens
from w_iso9660 import snapshot, read_at, need

sys.path.insert(0, str(INV))
from probe_resources import Archive, UtfTable, utf_xor
from probe_lua import lua_strings
import slz

OUT = ROOT / 'text/full'
MRON = re.compile(rb'MRON3\.00')
CP932_STRING = re.compile(rb'(?<![\x20-\x7e])(?:[\x20-\x7e\xa1-\xdf]|[\x81-\x9f\xe0-\xfc][\x40-\x7e\x80-\xfc]){3,256}\0')


def program_strings(raw, source):
    candidates = []
    for match in CP932_STRING.finditer(raw):
        try:
            text = match.group()[:-1].decode('cp932')
        except UnicodeDecodeError:
            continue
        kana = len(re.findall(r'[ぁ-ゖァ-ヺ]', text))
        if kana >= 2 and kana >= len(text) / 6 and '\ufffd' not in text:
            candidates.append({'source': source, 'offset': match.start(), 'encoding': 'cp932', 'text': text,
                               'status': 'program_string_candidate'})
    return candidates


def write_json(path, value):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    for attempt in range(8):
        try:
            temp.replace(path)
            break
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.25)


def open_loose_archive(stream, path):
    head = read_at(stream, 0, 16)
    body = read_at(stream, 16, struct.unpack_from('<Q', head, 8)[0])
    info = UtfTable(head + (body if body.startswith(b'@UTF') else utf_xor(body)), 0, b'CPK ').row(0)
    declared_end = info['ContentOffset'] + info['ContentSize']
    # DLC packages may omit the final member's sector padding.
    package = Archive(stream, {'lba': 0, 'size': declared_end, 'path': str(path)})
    actual_end = max(m['offset'] + m['stored_size'] for m in package.members.values())
    need(actual_end <= path.stat().st_size <= declared_end, f'missing literal bytes in {path.name}')
    return package


def extract(iso, *, loose_packages=(), output=OUT):
    counts = Counter()
    errors, resources = [], []
    bank = {}
    seen_texts = {}
    global_glyphs = set()
    script_japanese = []
    overlay_scan = []
    program_candidates = []
    images = []

    def fail(source, exc):
        errors.append({'source': source, 'error': str(exc)})

    def container(data, source, origin, base=0):
        need(data.startswith(b'MRON3.00'), 'invalid MRON signature')
        count = struct.unpack_from('<I', data, 8)[0]
        need(32 + 32 * count <= len(data), 'invalid MRON directory size')
        entries = [struct.unpack_from('<4sIII', data, 32 + i * 32) for i in range(count)]
        limits = dict(zip(sorted({e[3] for e in entries}), sorted({e[3] for e in entries})[1:] + [len(data)]))
        counts['mron'] += 1

        def unpack(i):
            tag, ident, size, offset = entries[i]
            need(32 + 32 * count <= offset < limits[offset], 'MRON entry is out of bounds')
            if data[offset:offset + 3] == b'SLZ':
                end = offset + 32 + struct.unpack_from('<I', data, offset + 8)[0]
                need(end <= limits[offset], 'compressed resource exceeds its entry')
                raw = slz.decompress(data, offset)
            else:
                need(offset + size <= limits[offset], 'raw resource exceeds its entry')
                raw = data[offset:offset + size]
            need(len(raw) == size, 'decoded resource length differs from MRON')
            return raw

        textures = defaultdict(list)
        for i, (tag, ident, size, offset) in enumerate(entries):
            counts['tag_' + tag[::-1].decode('ascii', errors='replace')] += 1
            if tag == b'TDMR':
                textures[ident].append(i)
        for i, (tag, ident, _, offset) in enumerate(entries):
            name = f'{source}/{i}'
            try:
                is_mron = data[offset:offset + 8] == b'MRON3.00'
                if tag == b'KEES' or is_mron:
                    counts['nested_entries'] += 1
                    raw = unpack(i)
                    if raw.startswith(b'MRON3.00'):
                        container(raw, name, origin, base + offset)
                    else:
                        counts['seek_non_mron'] += 1
                elif tag == b'-ECS':
                    raw = unpack(i)
                    constants, _ = lua_strings(raw)
                    counts['sce_parsed'] += 1
                    for kind, pos, value in constants:
                        if kind != 'constant' or value.isascii():
                            continue
                        for encoding in ('utf8', 'cp932'):
                            try:
                                text = value.decode(encoding)
                            except UnicodeDecodeError:
                                continue
                            if re.search(r'[ぁ-んァ-ヺ一-龯]', text):
                                script_japanese.append({'source': name, 'offset': pos, 'encoding': encoding, 'text': text})
                            break
                elif tag == b'YLVO':
                    raw = unpack(i)
                    candidates = program_strings(raw, name)
                    program_candidates.extend(candidates)
                    overlay_scan.append({'source': name, 'bytes': len(raw), 'embedded_mron_markers': len(MRON.findall(raw)),
                                         'raw_rmd_magic': raw.count(b' DMR'), 'jp_string_candidates': len(candidates)})
                elif loose_packages and tag in (b'GAMI', b'RGMI'):
                    raw = unpack(i)
                    images.append({'source': name, 'tag': tag[::-1].decode(), 'bytes': len(raw),
                                   'sha256': hashlib.sha256(raw).hexdigest()})
                elif tag == b'-DMR':
                    raw = unpack(i)
                    font = Rmd(raw)
                    need(0 <= font.msg_table <= font.text_base <= font.glyph_table <= len(raw), 'invalid RMD table offsets')
                    need(font.msg_table + 16 * font.msg_count <= font.text_base, 'message table exceeds next section')
                    need(font.glyph_table + 20 * font.glyph_count <= len(raw), 'glyph table exceeds RMD')
                    candidates = textures.get(ident, [])
                    texture_index = candidates[0] if len(candidates) == 1 else None
                    if len(candidates) > 1 and len({unpack(index) for index in candidates}) == 1:
                        texture_index = min(candidates, key=lambda index: abs(i - index))
                    rec = {'source': name, 'origin': origin, 'entry': i, 'resource_id': ident,
                           'offset_in_member': base + offset, 'rmd_sha256': hashlib.sha256(raw).hexdigest(),
                           'cell': font.cell, 'atlas': [font.atlas_w, font.atlas_h], 'glyph_count': font.glyph_count,
                           'message_count': font.msg_count, 'texture_entry': texture_index}
                    resources.append(rec)
                    counts['rmd'] += 1
                    if not font.msg_count:
                        counts['rmd_font_only'] += 1
                        continue
                    valid_glyphs = [i + 1 for i in range(font.glyph_count)
                                    if any(raw[font.glyph_table + i * 20:font.glyph_table + (i + 1) * 20])]
                    local_count = max(valid_glyphs, default=0)
                    rec['local_count'] = local_count
                    counts[f'cell_{font.cell}'] += 1
                    mapping = {}
                    if texture_index is not None and local_count:
                        try:
                            tex = FontTexture(unpack(texture_index))
                            need((tex.width, tex.height) == (font.atlas_w, font.atlas_h), 'RMDT/RMD dimensions differ')
                            mask = tex.mask()
                            for index in range(local_count):
                                rect, advance = font.glyph_rect(index)
                                x0, y0, x1, y1 = rect
                                need(0 <= x0 < x1 <= tex.width and 0 <= y0 < y1 <= tex.height, 'glyph UV exceeds atlas')
                                bmp = mask.crop(rect)
                                key = glyph_key(font.cell, bmp)
                                mapping[index] = key
                                bank.setdefault(key, {'width': bmp.width, 'height': bmp.height,
                                                      'alpha': bmp.tobytes().hex(), 'example': [name, index], 'uses': 0})
                            counts['rmd_paired'] += 1
                        except (ValueError, IndexError, struct.error) as exc:
                            counts['rmd_texture_errors'] += 1
                            fail(name + '/texture', exc)
                            mapping.clear()
                    elif local_count > 0:
                        counts['rmd_without_local_texture'] += 1
                    rows = []
                    for n, (mid, off, width, height) in enumerate(font.messages()):
                        oid = f'{name}:{mid}:{n}'
                        try:
                            tokens = list(font.tokens(off))
                            packed = encode_tokens(tokens)
                            start = font.text_base + off
                            need(start + len(packed) <= font.glyph_table and raw[start:start + len(packed)] == packed,
                                 'message byte round-trip or bounds failed')
                            needed = []
                            for tok in tokens:
                                if tok[0] != 'g':
                                    continue
                                code = tok[1]
                                if 1 <= code <= 297:
                                    global_glyphs.add(code)
                                else:
                                    need(301 <= code < 301 + local_count, f'local glyph index out of bounds: {code}')
                                    needed.append(code - 301)
                                    if code - 301 in mapping:
                                        bank[mapping[code - 301]]['uses'] += 1
                            rows.append({'id': oid, 'mid': mid, 'table_index': n, 'text_offset': off, 'raw_hex': packed.hex(),
                                         'width_field': width, 'height_field': height, 'local_indices': sorted(set(needed))})
                            counts['messages'] += 1
                        except (ValueError, IndexError, struct.error) as exc:
                            counts['message_errors'] += 1
                            fail(oid, exc)
                    # Equal full message streams across a size copy can seed verified source glyph IDs.
                    digest = hashlib.sha256(json.dumps([(r['mid'], r['raw_hex']) for r in rows]).encode()).hexdigest()
                    map_group = (digest, local_count)
                    rec['message_stream_sha256'] = digest
                    rec['rows'] = rows
                    rec['glyph_keys'] = mapping
                    if mapping:
                        seen_texts.setdefault(map_group, []).append(rec)
            except (ValueError, IndexError, struct.error, AssertionError) as exc:
                counts['entry_errors'] += 1
                fail(name, exc)

    def scan_package(package, archive_name, path):
        for member, info in package.members.items():
            source = f'{archive_name}/{member}'
            origin = {'path': path, 'cpk_id': int(member), 'cpk_offset': info['offset']}
            magic = bytes.fromhex(info['magic'])
            counts['cpk_members'] += 1
            try:
                if magic.startswith(b'MRON3.00'):
                    container(package.extract(member), source, origin)
                elif magic.startswith(b'SeekFile ver1.0 '):
                    counts['seek_files'] += 1
                    data = package.extract(member)
                    starts = [m.start() for m in MRON.finditer(data) if m.start() % 2048 == 0]
                    if not starts:
                        need(not any(data[16:]), 'SeekFile payload layout is unknown')
                        counts['empty_seek_files'] += 1
                    for begin, end in zip(starts, starts[1:] + [len(data)]):
                        counts['seek_children'] += 1
                        container(data[begin:end], f'{source}/s{begin // 2048}', origin, begin)
                else:
                    counts['other_cpk_' + magic[:4].decode('ascii', errors='replace')] += 1
            except (ValueError, IndexError, struct.error, AssertionError) as exc:
                counts['member_errors'] += 1
                fail(source, exc)

    if loose_packages:
        file_size = sum(path.stat().st_size for path in loose_packages)
        for path in loose_packages:
            with path.open('rb') as stream:
                scan_package(open_loose_archive(stream, path), path.stem, str(path))
    else:
        file_size = iso.stat().st_size
        with iso.open('rb') as stream:
            files, _ = snapshot(stream, file_size)
            for path, record in files.items():
                if record.data[25] & 2:
                    continue
                if path.endswith('.cpk'):
                    package = Archive(stream, {'lba': record.lba, 'size': record.size, 'path': path})
                    scan_package(package, 'ins' if '_ins.cpk' in path else 'main', path)
                elif path.endswith('.rif'):
                    counts['overlay'] += 1
                    container(read_at(stream, record.lba * 2048, record.size), 'rif/' + path.rsplit('/', 1)[1], {'path': path})

    for rec in resources:
        if rec.get('rows') and not rec['glyph_keys']:
            candidates = seen_texts.get((rec['message_stream_sha256'], rec['local_count']), [])
            # Direct comparison of the glyph records makes this safe even if a stream was reused with different fonts.
            matching = [x for x in candidates if x['cell'] == rec['cell'] and x['atlas'] == rec['atlas'] and
                        x['rmd_sha256'] == rec['rmd_sha256']]
            if len({tuple(x['glyph_keys'].items()) for x in matching}) == 1:
                rec['glyph_keys'] = matching[0]['glyph_keys']
                rec['texture_evidence'] = matching[0]['source']
                counts['rmd_texture_identical_copy'] += 1

    elf = ROOT / 'work/font_relocation_probe/EBOOT.elf'
    if iso is not None and elf.exists():
        program_candidates.extend(program_strings(elf.read_bytes(), 'EBOOT.elf'))
    report = {'source': str(iso), 'source_bytes': file_size, 'counts': counts, 'unique_bitmaps': len(bank),
              'global_glyph_ids_used': len(global_glyphs), 'errors': errors,
              'script_japanese_constants': len(script_japanese), 'program_string_candidates': len(program_candidates),
              'overlay_payloads': overlay_scan,
              'other_layers': {'EBOOT/OVLY': 'heuristic CP932 candidates, runtime consumer review pending', 'SCE': 'Lua constants decoded and Japanese candidates listed',
                               'IMAG/IMGR/PSMF/ACB': 'graphics, movies and sound outside text translation pass',
                               'INSDATA.DNS': 'install cache, not authoritative disc text source'}}
    if loose_packages:
        report['source'] = [str(path) for path in loose_packages]
        write_json(output / 'images.json', images)
    write_json(output / 'coverage.json', report)
    write_json(output / 'script_japanese_candidates.json', script_japanese)
    write_json(output / 'program_string_candidates.json', program_candidates)
    write_json(output / 'glyph_bitmaps.json', bank)
    for filename, values in [('resources.jsonl', resources)]:
        temp = output / (filename + '.tmp')
        with temp.open('w', encoding='utf8', newline='\n') as stream:
            for value in values:
                stream.write(json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n')
        temp.replace(output / filename)
    print(json.dumps({**report, 'errors': len(errors), 'example_errors': errors[:8]}, ensure_ascii=False))


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    extract(ROOT / '3078.iso')
