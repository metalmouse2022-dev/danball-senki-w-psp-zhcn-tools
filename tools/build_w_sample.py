"""Build a small Chinese font/text probe, preserving original message offsets.

Reuses reviewed translations; changes four local RMD/RMDT pairs only.
Use pack_w_sample.py and make_w_sample_iso.py for the separate ISO artifact.
"""
import json,struct,hashlib
from pathlib import Path
from collections import Counter
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from w_font import ROOT,FontTexture,Rmd,glyphs,encode_tokens,need

BASE=ROOT/'work/font_probe_v001'
OUT=ROOT/'work/sample_v001'
FACE=Path(r'C:\Windows\Fonts\msyh.ttc')


def align(value,step):return (value+step-1)//step*step
def sha(data):return hashlib.sha256(data).hexdigest()


def patch_pair(name,translations):
    old_r=(BASE/(name+'.rmd')).read_bytes();old_t=(BASE/(name+'.rmdt')).read_bytes()
    r=Rmd(old_r);t=FontTexture(old_t);gg=glyphs(r,t)
    all_msgs=list(r.messages());selected={row['message_id']:row for row in translations}
    need(len(selected)==len(translations),'duplicate target ID')
    old_tokens={mid:list(r.tokens(off)) for mid,off,_,_ in all_msgs}
    need(selected.keys()<=old_tokens.keys(),'missing requested message')
    # Reclaim only old local glyphs no longer used by any retained message.
    retained=Counter(tok[1]-301 for mid,tokens in old_tokens.items() if mid not in selected
                     for tok in tokens if tok[0]=='g' and tok[1]>=301)
    free=[i for i in range(len(gg)) if not retained[i]]
    chars=sorted(set(''.join(x['zh'] for x in translations)))
    new_count=max(0,len(chars)-len(free));old_local=len(gg)
    allocation=free[:len(chars)]+list(range(old_local,old_local+new_count))
    mapping=dict(zip(chars,allocation))
    occupied=np.zeros_like(t.indices,dtype=bool)
    for g in gg:
        x0,y0,x1,y1=g['rect'];occupied[y0:y1,x0:x1]=True
    spare=[];cell=r.cell
    ink_height={14:14,10:11}[cell]
    original_alpha=np.array(t.mask())
    for y in range(0,t.height-ink_height+1,ink_height):
        for x in range(0,t.width-cell+1,cell):
            if not occupied[y:y+ink_height,x:x+cell].any() and not original_alpha[y:y+ink_height,x:x+cell].any():
                spare.append((x,y,x+cell,y+ink_height))
    need(len(spare)>=new_count,'insufficient unused atlas space')
    # Keep native 14/10px typeface sizes. YaHei 10px has an 11px ink extent;
    # use an 11px UV rectangle (same advance) instead of clipping strokes.
    # These selected labels are single-line; runtime vertical fit is pending.
    pixel_size=cell
    face=ImageFont.truetype(str(FACE),pixel_size)
    top=999;bottom=-999
    missing=bytes(face.getmask('\uffff'))
    for c in chars:
        need(bytes(face.getmask(c))!=missing,f'missing typeface character {c}')
        canvas=Image.new('L',(48,48));ImageDraw.Draw(canvas).text((16,24),c,font=face,fill=255,anchor='ls')
        box=canvas.getbbox();need(box is not None,'empty Chinese glyph')
        need(box[0]>=16 and box[2]<=16+cell,'Chinese glyph exceeds cell width')
        top=min(top,box[1]-24);bottom=max(bottom,box[3]-24)
    need(bottom-top<=ink_height,'Chinese glyph exceeds ink rectangle height')
    baseline={14:12,10:9}[cell]
    need(0<=baseline+top and baseline+bottom<=ink_height,'fixed baseline clips a glyph')
    indices=t.indices.copy();records=[old_r[r.glyph_table+i*20:r.glyph_table+(i+1)*20] for i in range(r.glyph_count)]
    need(not any(b''.join(records[old_local:])),'reserved global records are not empty')
    records=records[:old_local]+[bytes(20)]*new_count+records[old_local:]
    new_rects={};expected_masks={}
    alpha=t.palette[:,3].astype(np.int16)
    frequencies=np.bincount(t.indices.ravel(),minlength=16)
    # Equal-alpha palette entries have identical visible ink. Prefer the
    # original atlas's common index (especially transparent padding).
    palette_order=np.argsort(-frequencies,kind='stable')
    changed=np.zeros_like(indices,dtype=bool)
    for c,i in mapping.items():
        rect=gg[i]['rect'] if i<old_local else spare[i-old_local]
        x0,y0,x1,y1=rect;need(x1-x0==cell and y1-y0==ink_height,'recycled glyph has a different cell')
        bitmap=Image.new('L',(cell,ink_height));ImageDraw.Draw(bitmap).text((0,baseline),c,font=face,fill=255,anchor='ls')
        pixels=np.array(bitmap).astype(np.int16)
        idx=palette_order[np.abs(pixels[:,:,None]-alpha[palette_order][None,None,:]).argmin(axis=2)].astype(np.uint8)
        indices[y0:y1,x0:x1]=idx;changed[y0:y1,x0:x1]=True
        records[i]=struct.pack('<BBH4f',cell,ink_height,0,x0/t.width,y0/t.height,x1/t.width,y1/t.height)
        new_rects[c]=rect;expected_masks[c]=t.palette[idx,3].tobytes()
    need(np.array_equal(indices[~changed],t.indices[~changed]),'non-target pixels changed')
    new_t=t.encode(indices);need(len(new_t)==len(old_t),'RMDT grew')
    new_r=bytearray(old_r[:r.glyph_table]);new_r.extend(b''.join(records))
    new_r.extend(bytes(align(len(new_r)-r.glyph_table,128)-(len(new_r)-r.glyph_table)))
    for o in (4,12):struct.pack_into('<I',new_r,o,len(new_r))
    for i in (3,4):struct.pack_into('<I',new_r,0x30+i*4,len(new_r)-16)
    struct.pack_into('<I',new_r,0x30+5*4,len(records))
    checked=[]
    global_r=Rmd((BASE/('main_1000_7.rmd' if cell==14 else 'main_1000_13.rmd')).read_bytes())
    for number,(mid,off,old_width,old_height) in enumerate(all_msgs):
        if mid not in selected:continue
        tokens=old_tokens[mid]
        need(all(tk[0]=='g' or tk[1] in (16,17) for tk in tokens),'sample has non-ruby controls')
        row=selected[mid];encoded=encode_tokens([('g',301+mapping[c]) for c in row['zh']])
        original=encode_tokens(tokens)
        need(len(encoded)<=len(original),'translated message exceeds its original byte slot')
        old_pixel_width=sum(gg[tk[1]-301]['advance'] if tk[1]>=301 else global_r.glyph_rect(tk[1]-1)[1]
                            for tk in tokens if tk[0]=='g')
        new_pixel_width=len(row['zh'])*cell
        need(new_pixel_width<=old_pixel_width,'translated label wider than original')
        start=r.text_base+off;new_r[start:start+len(original)]=encoded+bytes(len(original)-len(encoded))
        # Remove Japanese ruby only; simple single-line labels use native plain height.
        struct.pack_into('<ff',new_r,r.msg_table+number*16+8,0.0,{14:12.0,10:9.0}[cell])
        checked.append({'id':mid,'ja':row['ja'],'zh':row['zh'],'old_bytes':len(original),'new_bytes':len(encoded),
                        'old_width':old_pixel_width,'new_width':new_pixel_width})
    new_r=bytes(new_r);rr=Rmd(new_r);tt=FontTexture(new_t);new_g=glyphs(rr,tt)
    inverse={301+i:c for c,i in mapping.items()}
    for mid,off,_,_ in rr.messages():
        tok=list(rr.tokens(off))
        if mid in selected:
            need(''.join(inverse[x[1]] for x in tok)==selected[mid]['zh'],'Chinese message readback differs')
        else:need(tok==old_tokens[mid],'non-target message changed')
    for c,i in mapping.items():need(new_g[i]['bitmap'].tobytes()==expected_masks[c],'glyph pixel readback differs')
    (OUT/(name+'.rmd')).write_bytes(new_r);(OUT/(name+'.rmdt')).write_bytes(new_t)
    return {'name':name,'cell':cell,'raster_px':pixel_size,'ink_height':ink_height,'baseline':baseline,'old_rmd_bytes':len(old_r),'new_rmd_bytes':len(new_r),
            'texture_bytes':len(new_t),'old_local_glyphs':old_local,'reclaimable_slots':free,'added_slots':new_count,
            'chars':mapping,'rects':new_rects,'messages':checked,'untouched_messages':r.msg_count-len(checked),
            'rmd_sha256':sha(new_r),'rmdt_sha256':sha(new_t),'font_sha256':sha(FACE.read_bytes()),
            'pixels_outside_allocated_cells_unchanged':True},rr,tt


def preview(reports,fonts):
    ui=ImageFont.truetype(str(FACE),18);small=ImageFont.truetype(str(FACE),14)
    rows=[]
    for rep in reports:
        if rep['cell']!=14:continue
        for msg in rep['messages']:rows.append((rep,msg))
    image=Image.new('RGB',(1080,110+len(rows)*64),(22,29,39));d=ImageDraw.Draw(image)
    d.text((24,15),'纸箱战机 W · v001 离线资源读回预览（不是游戏截图）',font=ui,fill='white')
    d.text((24,50),'原文 / 译文                      14px 字格（放大 3 倍）                    10px 字格（放大 3 倍）',font=small,fill=(152,186,213))
    for n,(rep,msg) in enumerate(rows):
        y=96+n*64;d.text((24,y),f"{msg['id']}  {msg['ja']}",font=small,fill=(160,180,198))
        d.text((24,y+24),msg['zh'],font=ui,fill=(90,215,192))
        for suffix,x in [('',410),('small',760)]:
            name=rep['name'] if not suffix else rep['name'].replace('_89','_91').replace('_99','_101')
            r,t,info=fonts[name];gg=glyphs(r,t);pen=x
            for c in msg['zh']:
                g=gg[info['chars'][c]];bm=g['bitmap'].resize((g['bitmap'].width*3,g['bitmap'].height*3),Image.Resampling.NEAREST)
                image.paste((245,245,245),(pen,y+3),bm);pen+=g['advance']*3
    image.save(OUT/'sample_preview.png')


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    rows=json.loads((ROOT/'text/sample_v001.json').read_text(encoding='utf8'))
    reports=[];fonts={}
    for large,small in [('main_1000_89','main_1000_91'),('main_1000_99','main_1000_101')]:
        chosen=[r for r in rows if r['source']==large and r['sample_enabled']]
        for name in (large,small):
            rep,r,t=patch_pair(name,chosen);reports.append(rep);fonts[name]=(r,t,rep)
    preview(reports,fonts)
    (OUT/'resource_report.json').write_text(json.dumps({'pairs':reports,'runtime_passed':False},ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps([{k:v for k,v in r.items() if k not in ('chars','rects','messages')} for r in reports],ensure_ascii=False,indent=2))


if __name__=='__main__':main()
