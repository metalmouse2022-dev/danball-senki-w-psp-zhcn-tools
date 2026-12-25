"""Extract and deduplicate IMAG resources from the accepted v006 ISO."""
from collections import Counter
from pathlib import Path
import json
import struct
import io
import numpy as np
from PIL import Image,ImageDraw
from inventory_w_whiteblocks import Archive,snapshot,entries,index_only,payload,decode,seek_starts,sha
from w_aif import Aif
from w_font import ROOT,need

BASE=ROOT/'build/NPJH50618_zhCN_full_v006.iso'
WORK=ROOT/'work/images_v007'


def main():
    for name in ('raw','png','contacts'):
        (WORK/name).mkdir(parents=True,exist_ok=True)
    rows=[];unique={};errors=[]
    def walk(data,source):
        if data.startswith(b'SeekFile'):
            starts=seek_starts(data)
            for a,b in zip(starts,starts[1:]+[len(data)]):walk(data[a:b],f'{source}/s{a//2048}')
            return
        es=entries(data)
        if index_only(es):return
        for i,e in enumerate(es):
            tag,ident,size,pos=e;name=f'{source}/{i}'
            if tag==b'GAMI':
                packed=payload(data,e);raw=decode(packed);key=sha(raw)
                row={'source':name,'id':ident,'raw_size':len(raw),'packed_size':len(packed),'sha256':key}
                if key not in unique:
                    uid=len(unique);rec={'uid':uid,'sha256':key,'first_source':name,'sources':[]}
                    unique[key]=rec
                    stem=f'{uid:04d}'
                    (WORK/'raw'/f'{stem}.bin').write_bytes(raw)
                    try:
                        if raw.startswith(b'\x89PNG'):
                            img=Image.open(io.BytesIO(raw)).convert('RGBA');rec['type']='PNG'
                        else:
                            tex=Aif(raw);img=tex.image();rec.update(type='AIF',bpp=tex.bpp,swizzle=tex.swizzle,pixel_start=tex.pixel_start,format=hex(tex.format))
                            if tex.indices is not None:need(tex.encode_indices(tex.indices)==raw,'indexed roundtrip mismatch')
                            elif tex.bpp==32:need(tex.encode_rgba32(tex.rgba)==raw,'direct roundtrip mismatch')
                        img.save(WORK/'png'/f'{stem}.png')
                        rec.update(width=img.width,height=img.height)
                    except ValueError as error:
                        rec['error']=str(error);errors.append({'source':name,'uid':uid,'error':str(error),'head':raw[:96].hex()})
                unique[key]['sources'].append(name);row['uid']=unique[key]['uid'];rows.append(row)
            elif tag==b'KEES' or data[pos:pos+8]==b'MRON3.00':
                value=decode(payload(data,e))
                if value.startswith((b'MRON3.00',b'SeekFile')):walk(value,name)
    with BASE.open('rb') as f:
        fs,_=snapshot(f,BASE.stat().st_size)
        for path,r in fs.items():
            if not path.endswith('.cpk'):continue
            a=Archive(f,dict(path=path,lba=r.lba,size=r.size));kind='ins' if '_ins.cpk' in path else 'main'
            for member,info in a.members.items():
                if bytes.fromhex(info['magic']).startswith((b'MRON3.00',b'SeekFile')):walk(a.extract(member),f'{kind}/{member}')
    values=list(unique.values())
    result={'base':str(BASE),'entries':rows,'unique':values,'errors':errors}
    (WORK/'inventory.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    # Review sheets preserve aspect ratios; source PNGs retain native resolution.
    valid=[v for v in values if 'error' not in v]
    for page,start in enumerate(range(0,len(valid),48)):
        canvas=Image.new('RGB',(1536,8*210),(32,32,36));draw=ImageDraw.Draw(canvas)
        for i,rec in enumerate(valid[start:start+48]):
            im=Image.open(WORK/'png'/f"{rec['uid']:04d}.png").convert('RGBA')
            im.thumbnail((248,184))
            x=(i%6)*256;y=(i//6)*210
            draw.text((x+4,y+2),f"{rec['uid']:04d} {rec['first_source']} {rec['width']}x{rec['height']}",fill='white')
            canvas.paste(im,(x+4,y+22),im)
        canvas.save(WORK/'contacts'/f'{page:03d}.jpg',quality=90)
    print(json.dumps({'entries':len(rows),'unique':len(values),'errors':len(errors),'contact_pages':(len(valid)+47)//48,
                      'formats':dict(Counter(str((v.get('type','error'),v.get('bpp',0),v.get('swizzle',False))) for v in values))},default=str))


if __name__=='__main__':main()
