"""Reinsert reviewed 2.02 DLC translations and verify isolated PSP packages."""

import argparse
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
import hashlib
import shutil
import struct
import subprocess

import build_w_full as fonts
import pack_w_full as packer
from extract_w_text import open_loose_archive
from inventory_w_whiteblocks import decode, entries, index_only, payload, seek_starts, sha
from prepare_w_dlc_text import ROOT, WORK, EXTRACT, DLC_TEXT, dlc_globals
from prepare_w_translation import CONTROL, read_json, read_lines, write_json
from w_font import FontTexture, Rmd, need


def aligned(n, unit=16):
    return (n + unit - 1) // unit * unit


def translation_inputs(pilot):
    lib = {r['id']: r['zh'] for r in read_lines(DLC_TEXT / 'unique.jsonl') if r['zh']}
    for name in ('translation_memory.jsonl', 'reviewed_overrides.jsonl'):
        path = DLC_TEXT / name
        if path.exists():
            lib.update((r['id'], r['zh']) for r in read_lines(path))
    slot_file = DLC_TEXT / 'slot_overrides.jsonl'
    compact = {r['id']: r['zh'] for r in read_lines(slot_file)} if slot_file.exists() else {}
    grouped = defaultdict(list)
    for source_row in read_lines(DLC_TEXT / 'occurrences.jsonl'):
        source = source_row['source']
        if pilot and not source.startswith('ex02/55881/'):
            continue
        row = dict(source_row)
        if row['id'] in compact:
            row['uid'] = row['id']
            lib[row['uid']] = compact[row['id']]
        if not lib.get(row['uid']):
            row['uid'] = None
        if row['uid']:
            need(CONTROL.findall(lib[row['uid']]) == row['controls'], f"Control mismatch: {row['id']}")
        grouped[source].append(row)
    return lib, {source: rows for source, rows in grouped.items() if any(r['uid'] for r in rows)}


class DlcWriter:
    def __init__(self, library, rows, output):
        self.library = library
        self.rows = rows
        self.output = output
        self.sectors = {}
        self.failures = []
        self.success = []
        self.records = {r['source']: r for r in read_lines(EXTRACT / 'resources.jsonl') if r['source'] in rows}
        self.parents = {source.rsplit('/', 1)[0] for source in self.records}
        self.branches = {ancestor for source in self.records for ancestor in self.ancestors(source)}
        self.template = None
        self.font_ids = {}

    @staticmethod
    def ancestors(source):
        parts = source.split('/')
        return ('/'.join(parts[:i]) for i in range(2, len(parts)))

    @lru_cache(maxsize=128)
    def convert(self, raw, texture, variants, global_chars):
        rows = [{'mid': mid, 'uid': text} for mid, text in variants]
        names = {text: text for _, text in variants if text is not None}
        return fonts.convert_pair(raw, texture, {'source': 'DLC'}, rows, names, {}, global_chars=global_chars)[:2]

    def font(self, raw, texture, source):
        checked = {}
        for row in self.rows[source]:
            candidate = self.library.get(row['uid'])
            need(checked.setdefault(row['mid'], candidate) == candidate, f"Ambiguous duplicate message ID: {source}")
        global_chars = dlc_globals(self.records[source])
        if Rmd(raw).atlas_w:
            return self.convert(raw, texture, tuple(checked.items()), global_chars)
        # An atlas added to a global-only font needs independent texture linkage.
        return fonts.convert_pair(raw, texture, self.records[source], self.rows[source], self.library, {},
                                  global_chars=global_chars)[:2]

    @staticmethod
    def encode(raw, template):
        if not template.startswith(b'SLZ'):
            return raw
        packed = fonts.compress_words(raw, template) if template[3] == 3 else fonts.compress(raw, template)
        need(decode(packed) == raw, 'SLZ readback differs')
        return packed

    def mron(self, data, source, local_success):
        es = entries(data)
        if index_only(es):
            return data
        bodies = [payload(data, e) for e in es]
        replacements = {}
        for i, (tag, ident, size, offset) in enumerate(es):
            name = f'{source}/{i}'
            if name in self.branches:
                raw = decode(bodies[i])
                new = self.mron(raw, name, local_success)
                if new != raw:
                    replacements[i] = new, self.encode(new, bodies[i][:32])
            if name not in self.records:
                continue
            rec = self.records[name]
            raw = decode(bodies[i])
            need(tag == b'-DMR' and sha(raw) == rec['rmd_sha256'], f'Original font changed: {name}')
            old = Rmd(raw)
            tex_indices = [j for j,e in enumerate(es) if e[:2] == (b'TDMR', ident)]
            if old.atlas_w:
                tex_indices = [j for j in tex_indices if (lambda t: (t.width, t.height) == (old.atlas_w, old.atlas_h))(
                    FontTexture(decode(bodies[j])))]
                need(tex_indices, f'Local texture missing: {name}')
            old_texture = decode(bodies[tex_indices[0]]) if tex_indices else None
            need(all(decode(bodies[j]) == old_texture for j in tex_indices), f'Ambiguous texture: {name}')
            if old_texture is None:
                if self.template is None:
                    self.template = (ROOT / 'work/font_probe_v001/ins_1047_2.rmdt').read_bytes()
                old_texture = self.template
            try:
                new_rmd, new_texture = self.font(raw, old_texture, name)
            except (ValueError, OSError) as exc:
                self.failures.append({'source': name, 'reason': str(exc)})
                continue
            added_atlas = not old.atlas_w
            if added_atlas:
                new_rmd = bytearray(new_rmd)
                struct.pack_into('<I', new_rmd, 0x78, 1)
                new_rmd = bytes(new_rmd)
                new_texture = bytearray(new_texture)
                # The unused namespace is checked against the existing W font keys.
                key = (int.from_bytes(hashlib.sha256(name.encode()).digest()[:4], 'little') & 0xffffff80, 0x444c4357)
                need(self.font_ids.setdefault(key, name) == name, f'Texture key collision: {name}')
                for p in (0x20, 0xa8):
                    struct.pack_into('<II', new_texture, p, *key)
                new_texture = bytes(new_texture)
            if not tex_indices:
                tex_indices = [len(es)]
                es.append((b'TDMR', ident, len(new_texture), len(data)))
                bodies.append(bodies[i][:32])
            replacements[i] = new_rmd, self.encode(new_rmd, bodies[i][:32])
            for j in tex_indices:
                template = bytearray(bodies[j][:32])
                if added_atlas:
                    need(template.startswith(b'SLZ'), f'Unexpected atlas compression: {name}')
                    template[0x18] |= 1
                    struct.pack_into('<H', template, 0x1a, 16)
                complete = new_texture, self.encode(new_texture, bytes(template))
                need(j not in replacements or replacements[j] == complete, f'Shared texture conflicts: {name}')
                replacements[j] = complete
            local_success.append({'source': name, 'positions': sum(bool(r['uid']) for r in self.rows[name]),
                                  'rmd_sha256': sha(new_rmd), 'texture_sha256': sha(new_texture)})
        if not replacements:
            return data

        original_count = struct.unpack_from('<I', data, 8)[0]
        out = bytearray(data[:32 + original_count * 32])
        for tag, ident, size, offset in es[original_count:]:
            out += struct.pack('<4sIII', tag, ident, size, offset) + bytes(16)
        struct.pack_into('<I', out, 8, len(es))
        positions = {}
        for i in sorted(range(len(es)), key=lambda i: es[i][3]):
            _, _, size, offset = es[i]
            raw, packed = replacements.get(i, (None, bodies[i]))
            alias = offset, sha(packed)
            if alias not in positions:
                out.extend(bytes(aligned(len(out)) - len(out)))
                positions[alias] = len(out)
                out.extend(packed)
            struct.pack_into('<II', out, 32 + i * 32 + 8, len(raw) if raw is not None else size, positions[alias])
        out.extend(bytes(max(len(data), aligned(len(out))) - len(out)))
        for i, entry in enumerate(entries(out)):
            raw, packed = replacements.get(i, (None, bodies[i]))
            need(payload(out, entry) == packed and entry[2] == (len(raw) if raw is not None else es[i][2]),
                 f'MRON readback differs: {source}/{i}')
        return bytes(out)

    def member(self, data, source):
        if not data.startswith(b'SeekFile'):
            local = []
            result = self.mron(data, source, local)
            self.success.extend(local)
            return result
        starts = seek_starts(data)
        out = bytearray(data)
        translated, sectors = [], {}
        for start, end in zip(starts, starts[1:] + [len(data)]):
            name = f'{source}/s{start // 2048}'
            if name not in self.branches:
                continue
            local = []
            original = data[start:end]
            part = self.mron(original, name, local)
            if len(part) > len(original):
                self.failures.append({'source': name, 'reason': 'SeekFile sector span exceeded',
                                      'positions': sum(r['positions'] for r in local),
                                      'required': len(part), 'slot': len(original)})
                continue
            out[start:end] = part
            translated.extend(local)
            if local:
                es = entries(part)
                end_used = max([32 + len(es) * 32] + [e[3] + len(payload(part, e)) for e in es])
                sectors[source, start] = (aligned(end_used), len(original))
        self.success.extend(translated)
        self.sectors.update(sectors)
        return bytes(out)

    def indices(self, data, package, seek_id=None):
        es = entries(data)
        out = bytearray(data)
        if index_only(es):
            for i, (_, _, size, offset) in enumerate(es):
                key = (f'{package}/{seek_id}', offset)
                target = self.sectors.get(key)
                if target:
                    used, span = target
                    need(max(size, used) <= span, 'RIF segment length exceeds slot')
                    struct.pack_into('<I', out, 32 + i * 32 + 8, max(size, used))
        else:
            for tag, ident, size, offset in es:
                if size < 8 or data[offset:offset + 8] != b'MRON3.00':
                    continue
                out[offset:offset + size] = self.indices(data[offset:offset + size], package,
                                                         ident if tag == b'KEES' else None)
        return bytes(out)

    def repack(self, path):
        label = path.stem
        active = {source.split('/')[1] for source in self.branches if source.startswith(label + '/')}
        patches = {}
        with path.open('rb') as stream:
            archive = open_loose_archive(stream, path)
            for number, member in enumerate(sorted(active, key=int), 1):
                data = archive.extract(member)
                try:
                    result = self.member(data, f'{label}/{member}')
                except (ValueError, AssertionError, IndexError, KeyError) as exc:
                    self.failures.append({'source': f'{label}/{member}', 'reason': str(exc)})
                    continue
                if result != data:
                    patches[member] = self.save(label, member, data, result)
                if number % 128 == 0:
                    print(f'{label}: {number}/{len(active)} members processed', flush=True)
            if any(key[0].startswith(label + '/') for key in self.sectors):
                for member, meta in archive.members.items():
                    if not bytes.fromhex(meta['magic']).startswith(b'MRON3.00'):
                        continue
                    data = archive.extract(member)
                    before = Path(patches[member]['file']).read_bytes() if member in patches else data
                    result = self.indices(before, label)
                    if result != before:
                        patches[member] = self.save(label, member, data, result)
            if not patches:
                return None
            packer.WORK = self.output
            record = SimpleNamespace(lba=0, size=archive.item['size'])
            return packer.rebuild(path.name, record, stream, patches)

    def save(self, label, member, before, after):
        path = self.output / 'members' / f'{label}_{member}.bin'
        path.write_bytes(after)
        return {'file': str(path), 'size': len(after), 'sha256': sha(after), 'before_sha256': sha(before)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--revision', required=True)
    p.add_argument('--pilot', action='store_true')
    args = p.parse_args()
    fonts.FONT_METRICS_FIX = fonts.NATIVE_PIXEL_FIX = True
    output = WORK / args.revision
    (output / 'members').mkdir(parents=True, exist_ok=True)
    game = next((ROOT / '纸箱战机W JP原版DUMP和DLC').rglob('DA2File_psp_ex02.EDAT')).parent
    visible = ROOT / 'build' / ('DLC_2.02_zhCN_' + args.revision)
    target = visible / 'PSP/GAME/NPJH50618'
    target.mkdir(parents=True, exist_ok=True)
    need(not any(target.iterdir()), f'Build output already contains files: {target}')
    exe = WORK / 'work_refs/w_dlc_read_pgd.exe'
    library, rows = translation_inputs(args.pilot)
    writer = DlcWriter(library, rows, output)
    base_keys = read_json(ROOT / 'work/whiteblock_v006/inventory.json')['used_keys']
    need(all(high != 0x444c4357 for _, high in base_keys), 'DLC texture namespace already used in W')
    packages = []
    for stem in ('ex01', 'ex02', 'overlay'):
        name = f'DA2File_psp_{stem}.EDAT' if stem != 'overlay' else 'DA2FILE_PSP_OVL.DNS'
        suffix = '.cpk' if stem != 'overlay' else '.bin'
        report = writer.repack(WORK / (stem + suffix))
        original = game / name
        if report:
            new = Path(report['file'])
            with new.open('rb') as stream:
                archive = open_loose_archive(stream, new)
                last = max(row['offset'] + row['stored_size'] for row in archive.members.values())
            old = WORK / (stem + suffix)
            with old.open('rb') as stream:
                omitted = open_loose_archive(stream, old).item['size'] - old.stat().st_size
            with new.open('r+b') as stream:
                stream.truncate(max(last, new.stat().st_size - omitted))
            subprocess.run([str(exe), '--pack', str(original), str(new), str(target / name)], check=True)
            readback = output / (stem + '.readback')
            subprocess.run([str(exe), '--verify', str(target / name), str(readback)], check=True)
            with readback.open('rb') as found, new.open('rb') as wanted:
                need(hashlib.file_digest(found, 'sha256').digest() == hashlib.file_digest(wanted, 'sha256').digest(),
                     'Encrypted archive readback differs')
            readback.unlink()
            report['size'] = new.stat().st_size
            packages.append(dict(report, package=name))
        else:
            shutil.copyfile(original, target / name)
    shutil.copyfile(game / 'PBOOT.PBP', target / 'PBOOT.PBP')
    hashes = {}
    for path in target.iterdir():
        with path.open('rb') as stream:
            hashes[path.name] = hashlib.file_digest(stream, 'sha256').hexdigest()
    summary = {'pilot': args.pilot, 'packages': packages, 'tested_on_psp': False,
               'positions_written': sum(r['positions'] for r in writer.success), 'resources': writer.success,
               'positions_selected': sum(bool(row['uid']) for group in rows.values() for row in group),
               'failures': writer.failures, 'output': str(target), 'files': hashes}
    write_json(visible / 'build_report.json', summary)
    print({key: value for key,value in summary.items() if key not in ('resources', 'failures')})
    print('Failed containers:', len(writer.failures))


if __name__ == '__main__':
    main()
