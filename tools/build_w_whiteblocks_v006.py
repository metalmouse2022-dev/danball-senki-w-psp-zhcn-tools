"""Apply the accepted r01 loading fix to every affected v005 local font.

Run inventory_w_whiteblocks.py first. This postprocessor consumes the accepted
v005 ISO directly; it does not rerasterize fonts or depend on the removed r02 ISO.
"""
from collections import Counter
from pathlib import Path
import hashlib
import json
import struct

from inventory_w_whiteblocks import (BASE, BASE_SHA, WORK, ROOT, Archive, slz, sha,
                                    entries, index_only, payload, decode, seek_starts)
from build_w_full import compress_words
from w_slz_opt import compress
from w_font import need, Rmd, FontTexture
from w_iso9660 import snapshot, owners, read_at
import pack_w_full as packer

TARGET = ROOT / 'build/NPJH50618_zhCN_full_v006.iso'


def align(n, unit=16):
    return (n + unit - 1) // unit * unit


def main():
    inventory = json.loads((WORK / 'inventory.json').read_text('utf8'))
    targets = {t['source']: t for t in inventory['targets']}
    refs = {r['source']: r for r in inventory['seek_references']}
    old_reports = json.loads((ROOT / 'work/full_v005/resource_report.json').read_text('utf8'))
    translated_segments = {'/'.join(r['source'].split('/')[:3]) for r in old_reports
                           if r['source'].split('/')[2].startswith('s')}
    segment_ends = {k: s['payload_end'] for k, s in inventory['seek_segments'].items()}
    raw_reports, length_reports, container_reports = [], [], []
    seen = set()

    def repair(data, source, fixed_span=False):
        if data.startswith(b'SeekFile'):
            result = bytearray(data)
            starts = seek_starts(data)
            for start, end in zip(starts, starts[1:] + [len(data)]):
                key = f'{source}/s{start//2048}'
                if not any(t.startswith(key + '/') for t in targets):
                    continue
                part = repair(data[start:end], key, True)
                need(len(part) == end-start, 'SeekFile segment moved or grew')
                result[start:end] = part
                es = entries(part)
                segment_ends[key] = max([32 + len(es)*32] + [e[3]+len(payload(part,e)) for e in es])
            return bytes(result)
        es = entries(data)
        if index_only(es):
            ref = refs[source]
            out = bytearray(data)
            for row in ref['entries']:
                key = f"{source.split('/')[0]}/{ref['seek_id']}/s{row['offset']//2048}"
                if key not in translated_segments:
                    continue
                size = max(row['size'], align(segment_ends[key]))
                span = inventory['seek_segments'][key]['span']
                need(size <= span, f'RIF length overlaps next segment: {key}')
                if size != row['size']:
                    struct.pack_into('<I', out, 32 + row['index']*32 + 8, size)
                    length_reports.append({'source': source, 'index': row['index'], 'id': row['id'],
                                           'segment': key, 'offset': row['offset'],
                                           'before': row['size'], 'after': size,
                                           'payload_end': segment_ends[key], 'span': span})
            return bytes(out)
        bodies = [payload(data, e) for e in es]
        changed = {}
        def assign(i, value, header=None):
            need(i not in changed or changed[i][0] == value, 'conflicting replacements')
            old = bodies[i]
            if old[:3] == b'SLZ':
                template = header if header is not None else old[:32]
                encoded = compress_words(value, template) if template[3] == 3 else compress(value, template)
                need(slz.decompress(encoded) == value, 'SLZ write/read mismatch')
            else:
                encoded = value
            changed[i] = value, encoded

        for i, (tag, ident, size, pos) in enumerate(es):
            name = f'{source}/{i}'
            if name in targets:
                t = targets[name]
                raw = decode(bodies[i])
                need(tag == b'-DMR' and sha(raw) == t['rmd_sha256'], 'RMD base changed')
                need(struct.unpack_from('<I', raw, 0x78)[0] == 0, 'RMD already has textures')
                fr = bytearray(raw)
                struct.pack_into('<I', fr, 0x78, 1)
                need(fr[:0x78] == raw[:0x78] and fr[0x7c:] == raw[0x7c:], 'text or font metrics changed')
                assign(i, bytes(fr))
                texture_hash = None
                for j in t['texture_entries']:
                    im = decode(bodies[j])
                    need(sha(im) == t['texture_sha256'], 'texture base changed')
                    value = bytearray(im)
                    for offset in (0x20, 0xa8):
                        struct.pack_into('<II', value, offset, *t['new_key'])
                    header = bytearray(bodies[j][:32])
                    need(header[24:28].hex() == t['slz_metadata'], 'SLZ metadata changed')
                    header[0x18] |= 1
                    struct.pack_into('<H', header, 0x1a, 16)
                    # A full byte comparison enforces unchanged palettes, pixels, UUIDs and sizes.
                    masks = set(range(0x20,0x28)) | set(range(0xa8,0xb0))
                    need(all(a == b or k in masks for k,(a,b) in enumerate(zip(im,value))),
                         'unplanned texture content change')
                    FontTexture(bytes(value))
                    assign(j, bytes(value), bytes(header))
                    texture_hash = sha(value)
                need(name not in seen, 'duplicate target font')
                seen.add(name)
                raw_reports.append({**t, 'before_rmd_sha256': t['rmd_sha256'],
                                    'before_texture_sha256': t['texture_sha256'],
                                    'rmd_sha256': sha(fr), 'texture_sha256': texture_hash,
                                    'glyphs_text_metrics_pixels_unchanged': True})
            elif tag == b'KEES' or bodies[i].startswith(b'MRON3.00'):
                inner = decode(bodies[i])
                if inner.startswith((b'MRON3.00', b'SeekFile')):
                    updated = repair(inner, name)
                    if updated != inner:
                        assign(i, updated)
        if not changed:
            return data
        starts = sorted(set(e[3] for e in es))
        ends = dict(zip(starts, starts[1:] + [len(data)]))
        fits = all(len(v[1]) <= ends[es[i][3]]-es[i][3] and
                   sum(e[3] == es[i][3] for e in es) == 1 for i,v in changed.items())
        if fits:
            out = bytearray(data)
            for i,(raw,packed) in changed.items():
                pos = es[i][3]
                need(not any(data[pos+len(bodies[i]):ends[pos]]), 'selected slot has nonzero trailing data')
                out[pos:ends[pos]] = packed + bytes(ends[pos]-pos-len(packed))
                struct.pack_into('<I',out,32+i*32+8,len(raw))
        else:
            out = bytearray(data[:32+len(es)*32])
            aliases = {}
            for i in sorted(range(len(es)),key=lambda k: es[k][3]):
                out.extend(bytes(align(len(out))-len(out)))
                raw,packed = changed.get(i,(None,bodies[i]))
                alias = (es[i][3],sha(packed))
                pos = aliases.get(alias,len(out))
                struct.pack_into('<II',out,32+i*32+8,len(raw) if raw is not None else es[i][2],pos)
                if alias not in aliases:
                    aliases[alias]=pos
                    out += packed
            length = max(len(data),align(len(out)))
            need(not fixed_span or length <= len(data), f'SeekFile slot too small: {source}')
            out.extend(bytes(length-len(out)))
        new_es = entries(out)
        for i,(old,new) in enumerate(zip(es,new_es)):
            need(old[:2] == new[:2] and out[48+i*32:64+i*32] == data[48+i*32:64+i*32],
                 'resource identity metadata changed')
            got = payload(out,new)
            need(got == changed.get(i,(None,bodies[i]))[1], f'payload differs {source}/{i}')
            if i in changed:
                need(decode(got) == changed[i][0] and new[2] == len(changed[i][0]), 'raw readback differs')
            else:
                need(new[2] == old[2], 'unrelated resource length changed')
        live_intervals = sorted(set((e[3],e[3]+len(payload(out,e))) for e in new_es if e[2]))
        for a,b in zip(live_intervals,live_intervals[1:]):
            need(a[1] <= b[0], 'MRON payloads overlap')
        container_reports.append({'source': source, 'repacked': not fits,
                                  'before': len(data), 'after': len(out), 'changed_entries': len(changed)})
        return bytes(out)

    target_members = {'/'.join(t.split('/')[:2]) for t in targets}
    index_sources = {s for s,r in refs.items() if any(
        f"{s.split('/')[0]}/{r['seek_id']}/s{e['offset']//2048}" in translated_segments
        and align(segment_ends[f"{s.split('/')[0]}/{r['seek_id']}/s{e['offset']//2048}"]) > e['size']
        for e in r['entries'])}
    # Also refresh the two tables pointing into changed SeekFile members.
    index_sources |= {s for s,r in refs.items() if f"{s.split('/')[0]}/{r['seek_id']}" in target_members}
    index_members = {'/'.join(s.split('/')[:2]) for s in index_sources}
    patches, packages = [], []
    partial = TARGET.with_suffix('.iso.partial')
    need(not TARGET.exists() and not partial.exists(), 'refusing to overwrite v006')
    with BASE.open('rb') as src:
        files, ranges = snapshot(src, BASE.stat().st_size)
        archives = {('ins' if '_ins.cpk' in p else 'main'):(p,Archive(src,dict(path=p,lba=r.lba,size=r.size)))
                    for p,r in files.items() if p.endswith('.cpk')}
        # SeekFile payloads first, ordinary members next, dependent index tables last.
        order = sorted(target_members-index_members, key=lambda s: (s not in {'ins/1107','ins/1109'},s))
        order += sorted(index_members)
        for number,source in enumerate(order):
            kind,member = source.split('/')
            path,arc = archives[kind]
            need(not arc.members[member]['compressed'], 'outer compression unsupported')
            data = arc.extract(member)
            value = repair(data,source)
            if value == data:
                continue
            dest = WORK / f'{kind}_{member}.mron'
            dest.write_bytes(value)
            patches.append({'path':path,'member':member,'file':str(dest),'size':len(value),
                            'sha256':sha(value),'before_sha256':sha(data)})
            if number % 40 == 0:
                print('repaired members',number+1,'fonts',len(seen),flush=True)
        need(seen == targets.keys(), 'not all font targets were repaired')
        need((WORK/'ins_6580.mron').read_bytes() == (ROOT/'experiments/whiteblock_r01/ins_6580.mron').read_bytes(),
             'accepted r01 location member differs')
        packer.WORK = WORK
        for path in sorted({p['path'] for p in patches}):
            print('rebuilding',path,flush=True)
            packages.append(packer.rebuild(path,files[path],src,{p['member']:p for p in patches if p['path']==path}))
    size = BASE.stat().st_size
    for p in packages:
        p['lba'] = files[p['path']].lba
        start,end = p['lba']*2048,p['lba']*2048+p['size']
        need(set(owners(ranges,(start,end))) <= {p['path']}, 'CPK crosses another ISO file')
        size = max(size,end)
    size = align(size,2048)
    with BASE.open('rb') as src,partial.open('xb') as dst:
        h = hashlib.sha256()
        while chunk := src.read(4*1024*1024):
            h.update(chunk)
            dst.write(chunk)
        need(h.hexdigest() == BASE_SHA, 'accepted base hash differs')
        if dst.tell() < size:
            dst.write(bytes(size-dst.tell()))
        for p in packages:
            dst.seek(p['lba']*2048)
            with Path(p['file']).open('rb') as f:
                while chunk := f.read(4*1024*1024):
                    dst.write(chunk)
            dst.seek(files[p['path']].offset+10)
            dst.write(struct.pack('<I',p['size'])+struct.pack('>I',p['size']))
        dst.seek(16*2048+80)
        dst.write(struct.pack('<I',size//2048)+struct.pack('>I',size//2048))
    allowed = [(p['lba']*2048,p['lba']*2048+p['size']) for p in packages]
    allowed += [(files[p['path']].offset+10,files[p['path']].offset+18) for p in packages]
    allowed += [(16*2048+80,16*2048+88)]
    with BASE.open('rb') as src,partial.open('rb') as dst:
        final,_ = snapshot(dst,size)
        need(final.keys() == files.keys(), 'ISO file set changed')
        for name,old in files.items():
            if name not in {p['path'] for p in packages}:
                need(final[name] == old, 'unrelated ISO directory changed')
        for p in packages:
            rec = final[p['path']]
            need(rec.lba == p['lba'] and rec.size == p['size'], 'ISO extent mismatch')
            arc = Archive(dst,dict(path=p['path'],lba=rec.lba,size=rec.size))
            for patch in patches:
                if patch['path'] == p['path']:
                    need(sha(arc.extract(patch['member'])) == patch['sha256'], 'final ISO resource mismatch')
        cursor = 0
        for start,end in sorted(allowed)+[(BASE.stat().st_size,BASE.stat().st_size)]:
            while cursor < min(start,BASE.stat().st_size):
                n = min(4*1024*1024,start-cursor,BASE.stat().st_size-cursor)
                need(read_at(src,cursor,n) == read_at(dst,cursor,n), 'unrelated ISO bytes changed')
                cursor += n
            cursor = max(cursor,end)
        dst.seek(0)
        digest = hashlib.file_digest(dst,'sha256').hexdigest()
    partial.rename(TARGET)
    result = {'iso':str(TARGET),'sha256':digest,'size':size,'source':str(BASE),'source_sha256':BASE_SHA,
              'fixed_fonts':len(raw_reports),'repaired_registration_headers':sum(t['slz_metadata']=='00400100' for t in targets.values()),
              'unique_aligned_texture_keys':len(targets),'changed_members':len(patches),
              'corrected_seek_lengths':len(length_reports),'packages':packages,'resources':raw_reports,
              'seek_lengths':length_reports,'containers':container_reports,
              'offline_verified':True,'runtime_verified':False,
              'accepted_probe':{'name':'whiteblock_r01','user_verified':True,'date':'2026-11-17','member_6580_identical':True},
              'unchanged':['font pixels','font metrics','text','glyph counts','atlas dimensions','raw RMD/RMDT lengths','EBOOT','save data']}
    TARGET.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    (WORK/'patches.json').write_text(json.dumps(patches,ensure_ascii=False,indent=2),encoding='utf8')
    (WORK/'resource_report.json').write_text(json.dumps(raw_reports,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('resources','seek_lengths','containers','packages')},ensure_ascii=False),flush=True)


if __name__ == '__main__':
    main()
