"""Refresh the inherited v001 Chinese 10px glyphs inside the v002 output only."""
import json,struct,hashlib,sys
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from w_font import ROOT,INV,Rmd,FontTexture,glyphs,need
from w_slz_opt import compress
sys.path.insert(0,str(INV))
from probe_resources import Archive
from probe_slz import decode_slz
import slz


def refresh(reports,face):
    outdir=ROOT/'work/sample_v002'
    previous=json.loads((ROOT/'work/sample_v001/resource_report.json').read_text(encoding='utf8'))['pairs']
    inventory=json.loads((INV/'iso_inventory.json').read_text(encoding='utf8'))
    item=next(x for x in inventory['files'] if x['path'].endswith('/DA2File_psp.cpk'))
    with (ROOT/'build/NPJH50618_zhCN_font_sample_v001.iso').open('rb') as stream:
        archive=Archive(stream,item);original=archive.extract('1000');iso_offset=archive.base+archive.members['1000']['offset']
    count=struct.unpack_from('<I',original,8)[0]
    entries=[struct.unpack_from('<4sIII',original,32+i*32) for i in range(count)]
    result=bytearray(original);replacements={};sizes=[];font=ImageFont.truetype(str(face),10)
    missing=bytes(font.getmask('\uffff'))
    for report in previous:
        if report['cell']!=10:continue
        name=report['name'];entry=int(name.rsplit('_',1)[1])
        raw=slz.decompress(original,entries[entry][3]);texture=slz.decompress(original,entries[entry-1][3])
        need(raw==(ROOT/'work/sample_v001'/(name+'.rmd')).read_bytes(),'v001 RMD differs from receipt')
        need(texture==(ROOT/'work/sample_v001'/(name+'.rmdt')).read_bytes(),'v001 texture differs from receipt')
        r=Rmd(raw);t=FontTexture(texture);gg=glyphs(r,t);indices=t.indices.copy();newr=bytearray(raw)
        allowed=np.zeros_like(indices,bool);alpha=t.palette[:,3].astype(np.int16)
        order=np.argsort(-np.bincount(indices.ravel(),minlength=16),kind='stable');rects={};expected={}
        for ch,i in report['chars'].items():
            need(bytes(font.getmask(ch))!=missing,f'missing Fusion Pixel character {ch}')
            full=Image.new('L',(48,48));ImageDraw.Draw(full).text((16,24),ch,font=font,fill=255,anchor='ls');box=full.getbbox()
            need(box is not None and 16<=box[0] and box[2]<=26 and 0<=box[1]-24+9 and box[3]-24+9<=10,f'Fusion Pixel clips {ch}')
            bm=Image.new('L',(10,10));ImageDraw.Draw(bm).text((0,9),ch,font=font,fill=255,anchor='ls')
            values=np.array(bm).astype(np.int16);need(set(np.unique(values))<={0,255},'pixel font unexpectedly antialiased')
            pix=order[np.abs(values[:,:,None]-alpha[order]).argmin(2)].astype(np.uint8)
            x0,y0,x1,y1=gg[i]['rect'];need(x1-x0==10 and y1-y0==11,'unexpected inherited glyph cell')
            allowed[y0:y1,x0:x1]=True;indices[y0:y1,x0:x1]=order[np.abs(alpha[order]).argmin()]
            indices[y0:y0+10,x0:x1]=pix;rects[ch]=(x0,y0,x1,y0+10);expected[ch]=t.palette[pix,3].tobytes()
            struct.pack_into('<BBH4f',newr,r.glyph_table+i*20,10,10,0,x0/t.width,y0/t.height,x1/t.width,(y0+10)/t.height)
        need(np.array_equal(indices[~allowed],t.indices[~allowed]),'unselected inherited pixels changed')
        newr=bytes(newr);newt=t.encode(indices);rr=Rmd(newr);ng=glyphs(rr,FontTexture(newt))
        need(raw[:r.glyph_table]==newr[:r.glyph_table],'inherited text or message metadata changed')
        for i in range(r.glyph_count):
            if i not in report['chars'].values():need(raw[r.glyph_table+i*20:r.glyph_table+(i+1)*20]==newr[r.glyph_table+i*20:r.glyph_table+(i+1)*20],'unselected glyph record changed')
        for ch,i in report['chars'].items():need(ng[i]['bitmap'].tobytes()==expected[ch],'Fusion Pixel readback differs')
        for index,ext,data in [(entry-1,'rmdt',newt),(entry,'rmd',newr)]:
            start=entries[index][3];end=min([e[3] for e in entries if e[3]>start]+[len(original)])
            hdr=original[start:start+32];packed=compress(data,hdr);old_packed=32+struct.unpack_from('<I',hdr,8)[0]
            need(slz.decompress(packed)==data and decode_slz(packed)[0]==data,'refreshed SLZ readback differs')
            need(len(data)==entries[index][2] and len(packed)<=end-start,'refreshed resource exceeds original allocation')
            need(ext!='rmdt' or len(packed)<=old_packed,'refreshed texture exceeds v001 size')
            result[start:end]=packed+bytes(end-start-len(packed))
            (outdir/(name+'.'+ext)).write_bytes(data);(outdir/(name+'.'+ext+'.slz')).write_bytes(packed)
            replacements[index]={'entry':index,'name':name,'ext':ext}
            sizes.append({'name':name,'ext':ext,'entry':index,'old_packed':old_packed,'new_packed':len(packed),'slot':end-start,
                          'old_raw':len(data),'new_raw':len(data),'image_limit_ok':True,'comparison_baseline':'v001'})
        messages=[{'message_id':m['id'],'ja':m['ja'],'zh':m['zh']} for m in report['messages']]
        reports.append({'name':name,'cell':10,'ink_height':10,'baseline':9,'chars':report['chars'],'rects':rects,
                        'messages':messages,'inherited_font_refresh':True,'unchanged_messages':r.msg_count,
                        'unselected_pixels_identical':True,'rasterization':'native-pixel-font','typeface':str(face),
                        'font_sha256':hashlib.sha256(face.read_bytes()).hexdigest(),'text_and_message_metadata_unchanged':True})
    for i,e in enumerate(entries):
        start=e[3];end=min([x[3] for x in entries if x[3]>start]+[len(original)])
        need(result[32+i*32:64+i*32]==original[32+i*32:64+i*32],'inherited MRON metadata changed')
        if i not in replacements:need(result[start:end]==original[start:end],'unselected inherited entry changed')
        else:need(slz.decompress(result,start)==(outdir/(replacements[i]['name']+'.'+replacements[i]['ext'])).read_bytes(),'inherited member readback differs')
    need(len(result)==len(original),'inherited member length changed')
    output='DA2File_psp.cpk_1000.mron';(outdir/output).write_bytes(result)
    regions=json.loads((outdir/'patch_regions.json').read_text(encoding='utf8'))
    regions.append({'cpk':'DA2File_psp.cpk','id':1000,'file':output,'iso_offset':iso_offset,'size':len(result),
                    'sha256':hashlib.sha256(result).hexdigest(),'original_sha256':hashlib.sha256(original).hexdigest(),
                    'internal_shifts':[],'unchanged_entries':count-len(replacements),'entries':list(replacements.values()),
                    'baseline':'v001','all_entry_offsets_and_sizes_unchanged':True})
    (outdir/'patch_regions.json').write_text(json.dumps(regions,indent=2),encoding='utf8')
    compression=json.loads((outdir/'compression_report.json').read_text(encoding='utf8'))+sizes
    (outdir/'compression_report.json').write_text(json.dumps(compression,indent=2),encoding='utf8')
    print(json.dumps({'inherited_font_refresh':sizes},ensure_ascii=False),flush=True)
