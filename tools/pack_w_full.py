"""Rebuild W ITOC CPKs and write an isolated ISO with checked extents."""
from pathlib import Path
import argparse
import hashlib
import json
import struct
import sys

import pycdlib
from build_w_full import BASE, BASE_SHA, WORK, align, sha, slz
from w_font import ROOT, INV, need
from w_iso9660 import snapshot, read_at, owners
from prepare_w_translation import read_json, write_json

sys.path.insert(0, str(INV))
from probe_resources import Archive, UtfTable, utf_xor

FORMATS = {0:'B', 1:'b', 2:'H', 3:'h', 4:'I', 5:'i', 6:'Q', 7:'q', 8:'f', 9:'d', 10:'I', 11:'II'}


def verify_fonts(data, source, reports, seen):
    if data.startswith(b'SeekFile ver1.0 '):
        starts=[i for i in range(2048,len(data),2048) if data[i:i+8]==b'MRON3.00']
        for begin,end in zip(starts,starts[1:]+[len(data)]):
            verify_fonts(data[begin:end],f'{source}/s{begin//2048}',reports,seen)
        return
    need(data[:8]==b'MRON3.00','expected MRON')
    count=struct.unpack_from('<I',data,8)[0]
    entries=[struct.unpack_from('<4sIII',data,32+i*32) for i in range(count)]
    def raw(i):
        tag,ident,length,start=entries[i]
        value=slz.decompress(data,start) if data[start:start+3]==b'SLZ' else data[start:start+length]
        need(len(value)==length,'final resource length differs')
        return value
    for i,(tag,ident,length,start) in enumerate(entries):
        key=f'{source}/{i}'
        if key in reports:
            report=reports[key]
            need(tag==b'-DMR' and sha(raw(i))==report['rmd_sha256'],'final message resource differs')
            textures=[j for j,e in enumerate(entries) if e[:2]==(b'TDMR',ident)]
            need(textures and all(sha(raw(j))==report['texture_sha256'] for j in textures),
                 f'font texture lookup ambiguous or incorrect {key}')
            need(key not in seen,'duplicate source')
            seen.add(key)
        elif tag==b'KEES' or data[start:start+8]==b'MRON3.00':
            nested=raw(i)
            if nested[:8]==b'MRON3.00':verify_fonts(nested,key,reports,seen)


def utf(name, columns, rows):
    strings = bytearray()
    offsets = {}
    def string(value):
        if value not in offsets:
            offsets[value] = len(strings)
            strings.extend(value.encode('cp932') + b'\0')
        return offsets[value]
    table_name = string(name)
    descriptors = b''.join(struct.pack('>BI', 0x50 | typ, string(key)) for key, typ in columns)
    binary = bytearray()
    packed = bytearray()
    for row in rows:
        for key, typ in columns:
            value = row[key]
            if typ == 10:
                value = string(value)
            if typ == 11:
                packed += struct.pack('>II', len(binary), len(value))
                binary += value
            else:
                packed += struct.pack('>' + FORMATS[typ], value)
    row_offset = 32 + len(descriptors)
    string_offset = row_offset + len(packed)
    binary_offset = align(string_offset + len(strings), 8)
    size = binary_offset + len(binary)
    width = sum(struct.calcsize('>' + FORMATS[t]) for _, t in columns)
    header = struct.pack('>4sIIII IHHI', b'@UTF', size - 8, row_offset - 8, string_offset - 8,
                         binary_offset - 8, table_name, len(columns), width, len(rows))
    result = header + descriptors + packed + strings + bytes(binary_offset - string_offset - len(strings)) + binary
    need(len(result) == size, 'UTF table size differs')
    return bytes(result)


def rebuild(path, record, source, replacements):
    arc = Archive(source, dict(path=path, lba=record.lba, size=record.size))
    groups = {'DataL': [], 'DataH': []}
    sizes = {}
    for member, item in arc.members.items():
        size = replacements[member]['size'] if member in replacements else item['stored_size']
        extracted = size if member in replacements else item['unpacked_size']
        sizes[member] = size, extracted
        name = 'DataL' if max(size, extracted) <= 65535 else 'DataH'
        groups[name].append({'ID':int(member), 'FileSize':size, 'ExtractSize':extracted})
    sub = {key: utf('CpkItocL' if key == 'DataL' else 'CpkItocH',
                    [('ID',2),('FileSize',2 if key == 'DataL' else 4),('ExtractSize',2 if key == 'DataL' else 4)],rows)
           for key, rows in groups.items()}
    itoc = utf('CpkItocInfo',[('FilesL',4),('FilesH',4),('DataL',11),('DataH',11)],
               [{'FilesL':len(groups['DataL']), 'FilesH':len(groups['DataH']), **sub}])
    old_itoc = arc.table(arc.info['ItocOffset'], b'ITOC')
    old_header = arc.read(arc.info['ItocOffset'],16)
    encrypted = next(r['encrypted'] for r in arc.packets if r['magic']=='ITOC')
    itoc_packet = old_header[:8] + struct.pack('<Q',len(itoc)) + (utf_xor(itoc) if encrypted else itoc)
    content_offset = align(2048 + len(itoc_packet), 2048)
    content_size = sum(align(s,arc.info['Align']) for s,e in sizes.values())
    raw_header = bytearray(arc.read(0,16))
    header_table = arc.table(0,b'CPK ')
    header_body = bytes(header_table.data)
    header = raw_header + header_body
    for key,value in {'ItocOffset':2048,'ItocSize':len(itoc_packet), 'ContentOffset':content_offset,
                       'ContentSize':content_size, 'EnabledPackedSize':sum(s for s,e in sizes.values()),
                       'EnabledDataSize':sum(e for s,e in sizes.values())}.items():
        if header_table.row(0)[key] != value:
            header_table.patch(header,0,key,value)
    encrypted_header = next(r['encrypted'] for r in arc.packets if r['magic']=='CPK ')
    if encrypted_header:
        header[16:] = utf_xor(header[16:])
    target = WORK / Path(path).name
    with target.open('wb') as out:
        out.write(header)
        out.write(bytes(2048 - out.tell()))
        out.write(itoc_packet)
        out.write(bytes(content_offset - out.tell()))
        for member,item in arc.members.items():
            if member in replacements:
                patch = replacements[member]
                data = Path(patch['file']).read_bytes()
                need(sha(data)==patch['sha256'], 'member patch digest differs')
                need(sha(arc.extract(member))==patch['before_sha256'], 'baseline member changed')
            else:
                data = arc.read(item['offset'],item['stored_size'])
            out.write(data)
            out.write(bytes(align(len(data),arc.info['Align'])-len(data)))
        need(out.tell()==content_offset+content_size,'rebuilt CPK size differs')
    with target.open('rb') as f:
        result = Archive(f,dict(path=path,lba=0,size=target.stat().st_size))
        need(result.members.keys()==arc.members.keys(),'ITOC membership differs')
        for member,item in result.members.items():
            old=arc.members[member]
            need((item['stored_size'],item['unpacked_size'])==sizes[member], 'ITOC lengths differ')
            data=result.read(item['offset'],item['stored_size'])
            expected=(Path(replacements[member]['file']).read_bytes() if member in replacements else
                      arc.read(old['offset'],old['stored_size']))
            need(data==expected,'CPK final payload differs')
    return {'path':path,'file':str(target),'size':target.stat().st_size,'old_size':record.size,
            'members':len(arc.members),'changed_members':len(replacements)}


def main():
    global WORK
    parser=argparse.ArgumentParser()
    parser.add_argument('--revision',choices=('v003','v004','v005'),default='v003')
    args=parser.parse_args()
    WORK=ROOT/('work/full_'+args.revision)
    coverage = read_json(WORK/'coverage.json')
    need(not coverage['failed_members'] and not coverage['missing_fonts'],'resource conversion incomplete')
    changes = read_json(WORK/'patches.json')
    reports={r['source']:r for r in read_json(WORK/'resource_report.json')}
    seen=set()
    for patch in changes:
        source=('ins/' if '_ins.cpk' in patch['path'] else 'main/')+patch['member']
        verify_fonts(Path(patch['file']).read_bytes(),source,reports,seen)
    need(seen==reports.keys() and sum(r['messages'] for r in reports.values())==50223,'full translated font coverage differs')
    target=ROOT/f'build/NPJH50618_zhCN_full_{args.revision}.iso'
    partial=target.with_suffix('.iso.partial')
    need(not target.exists() and not partial.exists(),'refusing to overwrite output')
    packages=[]
    with BASE.open('rb') as f:
        files,ranges=snapshot(f,BASE.stat().st_size)
        for path in sorted({r['path'] for r in changes}):
            packages.append(rebuild(path,files[path],f,{r['member']:r for r in changes if r['path']==path}))
    # Prefer the already accepted extents, allowing growth only into unowned bytes.
    patches=[]
    image_size=BASE.stat().st_size
    for package in sorted(packages,key=lambda x:files[x['path']].lba):
        old=files[package['path']]
        start=old.lba*2048
        end=start+package['size']
        need(not (set(owners(ranges,(start,end)))-{package['path']}),'expanded CPK overlaps another ISO owner')
        image_size=max(image_size,end)
        package['lba']=old.lba
        patches.append((start,end,Path(package['file'])))
    image_size=align(image_size,2048)
    with BASE.open('rb') as src,partial.open('xb') as dst:
        while chunk:=src.read(4*1024*1024):dst.write(chunk)
        if image_size>dst.tell():dst.write(bytes(image_size-dst.tell()))
        for start,end,file in patches:
            dst.seek(start)
            with file.open('rb') as f:
                while chunk:=f.read(4*1024*1024):dst.write(chunk)
        for package in packages:
            record=files[package['path']]
            dst.seek(record.offset+10)
            dst.write(struct.pack('<I',package['size'])+struct.pack('>I',package['size']))
        dst.seek(16*2048+80)
        dst.write(struct.pack('<I',image_size//2048)+struct.pack('>I',image_size//2048))
    with partial.open('rb') as f,BASE.open('rb') as original:
        updated,used=snapshot(f,image_size)
        need(updated.keys()==files.keys(),'ISO paths changed')
        for name,old in files.items():
            got=updated[name]
            if name in {p['path'] for p in packages}:
                package=next(p for p in packages if p['path']==name)
                need(got.lba==package['lba'] and got.size==package['size'],'ISO CPK extent differs')
                with Path(package['file']).open('rb') as pkg:
                    f.seek(got.lba*2048)
                    while b:=pkg.read(4*1024*1024):need(f.read(len(b))==b,'ISO package readback differs')
            else:
                need(got==old,'unrelated ISO record differs')
        # Complete byte comparison outside the two CPK spans and the three size fields.
        allowed=[(start,end) for start,end,_ in patches]+[(16*2048+80,16*2048+88)]
        allowed += [(files[p['path']].offset+10,files[p['path']].offset+18) for p in packages]
        cursor=0
        for start,end in sorted(allowed)+[(BASE.stat().st_size,BASE.stat().st_size)]:
            while cursor<min(start,BASE.stat().st_size):
                n=min(4*1024*1024,start-cursor,BASE.stat().st_size-cursor)
                need(read_at(f,cursor,n)==read_at(original,cursor,n),'unexpected ISO byte difference')
                cursor+=n
            cursor=max(cursor,end)
        original.seek(0)
        need(hashlib.file_digest(original,'sha256').hexdigest()==BASE_SHA,'approved r02 hash differs')
        f.seek(0)
        final_sha=hashlib.file_digest(f,'sha256').hexdigest()
    iso=pycdlib.PyCdlib();iso.open(str(partial))
    for p in packages:
        rec=iso.get_record(iso_path=p['path']);need(rec.data_length==p['size'] and rec.extent_location()==p['lba'],'second ISO reader disagrees')
    iso.close()
    partial.rename(target)
    report={'iso':str(target),'sha256':final_sha,'size':image_size,'source':str(BASE),'source_sha256':BASE_SHA,
            'packages':packages,'offline_verified':True,'runtime_verified':False,'resource_coverage':coverage,
            'unchanged_file_bytes_verified':True,'cpk_all_members_read_back':True,
            'translated_message_occurrences':50223,'verified_font_resources':len(seen),
            'all_font_texture_ID_lookups_verified':True}
    write_json(target.with_suffix('.json'),report)
    print(json.dumps({k:report[k] for k in ('iso','sha256','size','offline_verified')},ensure_ascii=False))


if __name__=='__main__':main()
