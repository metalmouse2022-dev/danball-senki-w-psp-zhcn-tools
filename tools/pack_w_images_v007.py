"""Patch validated image streams in their original v006 slots; never grow a resource."""
from pathlib import Path
import hashlib
import json
import struct
import sys

import pycdlib
from inventory_w_whiteblocks import ROOT,Archive,entries,payload,decode,seek_starts,sha
from w_iso9660 import snapshot,read_at
from w_font import need

BASE=ROOT/'build/NPJH50618_zhCN_full_v006.iso'
BASE_SHA='b78b8230d0819541eaf4fcca29d0ce85574b24801d0976ab399bc82bcc6fd365'
WORK=ROOT/'work/images_v007'
TARGET=ROOT/'build/NPJH50618_zhCN_full_v007.iso'


class Reader:
    def __init__(self,stream,files):
        self.stream=stream;self.files=files;self.cache={}
        self.arcs={('ins' if '_ins.cpk' in p else 'main'):Archive(stream,dict(path=p,lba=r.lba,size=r.size))
                   for p,r in files.items() if p.endswith('.cpk')}

    def locate(self,source):
        kind,member,*parts=source.split('/')
        arc=self.arcs[kind];item=arc.members[member]
        need(not item['compressed'],'compressed outer CPK member cannot be patched in place')
        if (kind,member) not in self.cache:self.cache[kind,member]=arc.extract(member)
        data=self.cache[kind,member]
        absolute=arc.base+item['offset']
        for part in parts[:-1]:
            if part.startswith('s'):
                start=int(part[1:])*2048
                need(data.startswith(b'SeekFile'),'segment selector outside SeekFile')
                starts=seek_starts(data);need(start in starts,'missing SeekFile segment')
                n=starts.index(start);end=starts[n+1] if n+1<len(starts) else len(data)
                data=data[start:end];absolute+=start
            else:
                e=entries(data)[int(part)];inner=payload(data,e)
                need(not inner.startswith(b'SLZ'),'compressed parent needs a separate bounded rebuild')
                data=inner;absolute+=e[3]
        es=entries(data);index=int(parts[-1]);e=es[index]
        need(e[0]==b'GAMI','image source is not IMAG')
        packed=payload(data,e)
        return absolute+e[3],absolute+32+index*32+8,packed,e,es,data


def main():
    rendered=json.loads((WORK/'render_report.json').read_text('utf8'))
    budget=json.loads((WORK/'budget_report.json').read_text('utf8'))
    system=json.loads((WORK/'system/patches.json').read_text('utf8'))
    need(not rendered['errors'] and not budget['failed'],'unresolved image render/budget failure')
    need(budget['passed'],'no image replacements')
    partial=TARGET.with_suffix('.iso.partial')
    need(not TARGET.exists() and not partial.exists(),'refusing to overwrite v007')
    sources={r['source'] for r in budget['passed']}
    ops={};records=[]
    def patch(start,old,new,reason):
        need(len(new)==len(old),'physical patch length changed')
        key=start,len(old)
        if key in ops:
            need(ops[key]['data']==new,'conflicting aliases for one physical slot')
            ops[key]['reasons'].append(reason)
        else:ops[key]={'start':start,'length':len(old),'before_sha256':sha(old),'after_sha256':sha(new),
                       'data':new,'reasons':[reason]}
    with BASE.open('rb') as src:
        files,_=snapshot(src,BASE.stat().st_size);reader=Reader(src,files)
        for row in budget['passed']:
            start,meta,old,e,es,data=reader.locate(row['source'])
            new=Path(row['file']).read_bytes()
            need(sha(old)==row['before_packed_sha256'],'image slot differs from accepted source')
            need(len(new)<=len(old) and sha(decode(new))==row['raw_sha256'],'packed image verification failed')
            need(e[2]==row['old_raw'] and row['raw']<=e[2],'raw image capacity changed')
            parent=row['source'].rsplit('/',1)[0]
            for j,sibling in enumerate(es):
                if not sibling[2] or sibling is e:continue
                other=payload(data,sibling)
                if sibling[3]==e[3]:
                    need(f'{parent}/{j}' in sources,'selected slot has an untouched alias')
                else:
                    need(sibling[3]+len(other)<=e[3] or e[3]+len(old)<=sibling[3],
                         'selected image stream overlaps another resource')
            patch(start,old,new+bytes(len(old)-len(new)),row['source'])
            if row['raw']!=row['old_raw']:
                patch(meta,struct.pack('<I',row['old_raw']),struct.pack('<I',row['raw']),row['source']+' raw length')
            records.append({**row,'iso_offset':start,'raw_length_field':meta})
        for row in system['patches']:
            rec=files[row['path']];old=read_at(src,rec.lba*2048,rec.size);new=Path(row['new_file']).read_bytes()
            need(sha(old)==row['sha256'] and sha(new)==row['new_sha256'],'system PNG digest differs')
            need(len(new)<=len(old),'system PNG exceeds original file')
            patch(rec.lba*2048,old,new+bytes(len(old)-len(new)),row['path'])
            if len(new)!=len(old):
                patch(rec.offset+10,struct.pack('<I',len(old))+struct.pack('>I',len(old)),
                      struct.pack('<I',len(new))+struct.pack('>I',len(new)),row['path']+' ISO length')
        ordered=sorted(ops.values(),key=lambda r:r['start'])
        for a,b in zip(ordered,ordered[1:]):need(a['start']+a['length']<=b['start'],'patch operations overlap')
        src.seek(0);source_hash=hashlib.sha256()
        with partial.open('xb') as dst:
            while block:=src.read(4*1024*1024):source_hash.update(block);dst.write(block)
            need(source_hash.hexdigest()==BASE_SHA,'v006 no longer matches accepted baseline')
            for op in ordered:
                need(sha(read_at(src,op['start'],op['length']))==op['before_sha256'],'patch preimage changed')
                dst.seek(op['start']);dst.write(op['data'])
    with partial.open('rb') as final,BASE.open('rb') as src:
        need(partial.stat().st_size==BASE.stat().st_size,'ISO grew')
        updated,_=snapshot(final,partial.stat().st_size)
        need(updated.keys()==files.keys(),'ISO file list changed')
        pngs={r['path']:r for r in system['patches']}
        for path,rec in updated.items():
            old=files[path]
            if path in pngs:
                need(rec.lba==old.lba and rec.size==pngs[path]['new_size'],'system PNG directory mismatch')
                need(sha(read_at(final,rec.lba*2048,rec.size))==pngs[path]['new_sha256'],'system PNG readback failed')
            else:need(rec==old,'unrelated ISO directory record changed')
        reader=Reader(final,updated)
        for row in records:
            start,meta,packed,e,_,_=reader.locate(row['source'])
            need(start==row['iso_offset'] and e[2]==row['raw'],'image position/raw length differs')
            need(len(packed)==row['packed'] and sha(decode(packed))==row['raw_sha256'],'final image readback failed')
        cursor=0
        for op in ordered+[{'start':BASE.stat().st_size,'length':0}]:
            while cursor<op['start']:
                n=min(4*1024*1024,op['start']-cursor)
                need(read_at(src,cursor,n)==read_at(final,cursor,n),'unrelated ISO bytes changed')
                cursor+=n
            if op['length']:
                need(sha(read_at(final,op['start'],op['length']))==op['after_sha256'],'physical patch readback failed')
            cursor=op['start']+op['length']
        final.seek(0);digest=hashlib.file_digest(final,'sha256').hexdigest()
    checker=pycdlib.PyCdlib();checker.open(str(partial))
    for row in system['patches']:
        rec=checker.get_record(iso_path=row['path'])
        need(rec.data_length==row['new_size'] and rec.extent_location()==files[row['path']].lba,'independent ISO reader disagrees')
    checker.close();partial.rename(TARGET)
    result={'iso':str(TARGET),'sha256':digest,'size':TARGET.stat().st_size,'base':str(BASE),'base_sha256':BASE_SHA,
            'changed_image_resources':len({r['uid'] for r in records}),
            'image_occurrences':len(records),'system_pngs':len(system['patches']),
            'operations':[{k:v for k,v in r.items() if k!='data'} for r in ordered],
            'images':records,'system_images':system['patches'],
            'limits':{'all_packed_not_larger':True,'all_raw_not_larger':True,'native_texture_dimensions_unchanged':True,
                      'no_member_relocation':True,'unrelated_iso_bytes_identical':True},
            'offline_verified':True,'runtime_verified':False,
            'excluded':['art gallery','setting/reference artwork','name-entry character sheet'],
            'remaining':'Unreliably readable microscopic text/sample chat inside help screenshots is retained; principal labels and all help explanations are localized.'}
    TARGET.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('operations','images','system_images')},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
