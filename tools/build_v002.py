"""Build the seven screenshot-selected texts, retaining the v001 ISO baseline."""
import json,struct,hashlib,sys
from collections import Counter
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from w_font import ROOT,INV,FontTexture,Rmd,glyphs,encode_tokens,need
from build_w_sample import FACE,align
from w_slz_opt import compress
sys.path.insert(0,str(INV))
from probe_resources import Archive
from probe_slz import decode_slz
import slz

BASE=ROOT/'work/early_v002'
OUT=ROOT/'work/sample_v002'
FUSION=Path(r'fonts/pixel/Fusion-Pixel_10px_等宽_简体_v2026.11.10.ttf')


def patch_pair(name,rows):
    raw=(BASE/(name+'.rmd')).read_bytes();texture=(BASE/(name+'.rmdt')).read_bytes()
    r=Rmd(raw);t=FontTexture(texture);gg=glyphs(r,t);cell=r.cell;ink_h=cell
    selected={x['message_id']:x for x in rows};messages=list(r.messages())
    tokens={mid:list(r.tokens(off)) for mid,off,_,_ in messages}
    need(selected.keys()<=tokens.keys(),'missing target')
    retained=Counter(tk[1]-301 for mid,ts in tokens.items() if mid not in selected for tk in ts if tk[0]=='g' and tk[1]>=301)
    free=[i for i in range(len(gg)) if not retained[i]]
    chars=sorted(set(''.join(x['zh'] for x in rows).replace('\n','')))
    reusable=[i for i in free if gg[i]['rect'][2]-gg[i]['rect'][0]==cell and gg[i]['rect'][3]-gg[i]['rect'][1]==ink_h]
    added=max(0,len(chars)-len(reusable));old_local=len(gg)
    char_ids=dict(zip(chars,reusable[:len(chars)]+list(range(old_local,old_local+added))))
    indices=t.indices.copy();occupied=np.zeros_like(indices,bool);oldalpha=np.array(t.mask())
    for g in gg:
        x0,y0,x1,y1=g['rect'];occupied[y0:y1,x0:x1]=True
    spare=[(x,y,x+cell,y+ink_h) for y in range(0,t.height-ink_h+1,ink_h) for x in range(0,t.width-cell+1,cell)
           if not occupied[y:y+ink_h,x:x+cell].any() and not oldalpha[y:y+ink_h,x:x+cell].any()]
    need(len(spare)>=added,'atlas lacks unused cells')
    records=[raw[r.glyph_table+i*20:r.glyph_table+(i+1)*20] for i in range(r.glyph_count)]
    need(not any(b''.join(records[old_local:])),'nonempty reserved global records')
    records=records[:old_local]+[bytes(20)]*added+records[old_local:]
    face=FUSION if cell==10 else FACE
    font=ImageFont.truetype(str(face),cell);baseline={14:12,10:9}[cell]
    missing=bytes(font.getmask('\uffff'))
    palette=t.palette[:,3].astype(np.int16);order=np.argsort(-np.bincount(indices.ravel(),minlength=16),kind='stable')
    allowed=np.zeros_like(indices,bool);expected={};rects={};draw_offsets={}
    for ch,idx in char_ids.items():
        need(bytes(font.getmask(ch))!=missing,f'missing font character {ch}')
        mode='L'
        full=Image.new(mode,(64,64));ImageDraw.Draw(full).text((20,24),ch,font=font,fill=255,anchor='ls')
        box=full.getbbox();need(box is not None and box[2]-box[0]<=cell and 0<=box[1]-24+baseline and box[3]-24+baseline<=ink_h,f'font clips {ch}')
        dx=max(0,20-box[0])
        if box[2]-20+dx>cell:dx=cell-(box[2]-20)
        draw_offsets[ch]=dx
        bm=Image.new(mode,(cell,ink_h));ImageDraw.Draw(bm).text((dx,baseline),ch,font=font,fill=255,anchor='ls')
        values=np.array(bm.convert('L')).astype(np.int16)
        pix=order[np.abs(values[:,:,None]-palette[order]).argmin(2)].astype(np.uint8)
        rect=gg[idx]['rect'] if idx<old_local else spare[idx-old_local]
        x0,y0,x1,y1=rect;indices[y0:y1,x0:x1]=pix;allowed[y0:y1,x0:x1]=True
        records[idx]=struct.pack('<BBH4f',cell,ink_h,0,x0/t.width,y0/t.height,x1/t.width,y1/t.height)
        expected[ch]=t.palette[pix,3].tobytes();rects[ch]=rect
    need(np.array_equal(indices[~allowed],t.indices[~allowed]),'non-target pixels changed')
    newt=t.encode(indices)
    newr=bytearray(raw[:r.glyph_table])+bytearray(b''.join(records))
    newr.extend(bytes(align(len(newr)-r.glyph_table,128)-(len(newr)-r.glyph_table)))
    for pos in (4,12):struct.pack_into('<I',newr,pos,len(newr))
    for field in (3,4):struct.pack_into('<I',newr,0x30+field*4,len(newr)-16)
    struct.pack_into('<I',newr,0x44,len(records))
    globalr=Rmd((ROOT/'work/font_probe_v001'/('main_1000_7.rmd' if cell==14 else 'main_1000_13.rmd')).read_bytes())
    changed=[]
    for table_index,(mid,off,w,h) in enumerate(messages):
        if mid not in selected:continue
        row=selected[mid];orig=tokens[mid]
        need(all(tk[0]=='g' or tk[1] in (0,6,16,17) for tk in orig),'unknown flow control')
        need(sum(tk[0]=='ctl' and tk[1]==0 for tk in orig)==row['zh'].count('\n'),'newline count changed')
        need(not any(tk[0]=='ctl' and tk[1]==6 for tk in orig[:-1]),'non-terminal page control')
        new=[('ctl',0,b'') if ch=='\n' else ('g',301+char_ids[ch]) for ch in row['zh']]
        if orig[-1]==('ctl',6,b''):new.append(orig[-1])
        original=encode_tokens(orig);encoded=encode_tokens(new)
        need(len(encoded)<=len(original),'translated text exceeds original slot')
        old_widths=[0]
        for tk in orig:
            if tk[0]=='g':old_widths[-1]+=gg[tk[1]-301]['advance'] if tk[1]>=301 else globalr.glyph_rect(tk[1]-1)[1]
            elif tk[1]==0:old_widths.append(0)
        widths=[len(line)*cell for line in row['zh'].split('\n')]
        need(max(widths)<=max(old_widths),'translated line exceeds original maximum width')
        pos=r.text_base+off;newr[pos:pos+len(original)]=encoded+bytes(len(original)-len(encoded))
        height=len(widths)*{14:12,10:9}[cell]
        struct.pack_into('<ff',newr,r.msg_table+16*table_index+8,0.0,height)
        changed.append({**row,'old_widths':old_widths,'new_widths':widths,'old_height':h,'new_height':height,'old_bytes':len(original),'new_bytes':len(encoded),'flow_controls_preserved':True})
    newr=bytes(newr);rr=Rmd(newr);tt=FontTexture(newt);ng=glyphs(rr,tt);inverse={301+i:c for c,i in char_ids.items()}
    for mid,off,_,_ in rr.messages():
        ts=list(rr.tokens(off))
        if mid not in selected:need(ts==tokens[mid],'unselected message changed')
        else:
            visible=''.join(inverse[tk[1]] if tk[0]=='g' else '\n' if tk[1]==0 else '' for tk in ts)
            need(visible==selected[mid]['zh'],'translation readback differs')
    for ch,i in char_ids.items():need(ng[i]['bitmap'].tobytes()==expected[ch],'glyph readback differs')
    (OUT/(name+'.rmd')).write_bytes(newr);(OUT/(name+'.rmdt')).write_bytes(newt)
    report={'name':name,'cell':cell,'ink_height':ink_h,'baseline':baseline,'recycled':reusable[:len(chars)],'added':added,'chars':char_ids,
            'rects':rects,'messages':changed,'unchanged_messages':r.msg_count-len(selected),'old_raw_bytes':len(raw),'new_raw_bytes':len(newr),
            'texture_bytes':len(newt),'unselected_pixels_identical':True,'typeface':str(face),'font_sha256':hashlib.sha256(face.read_bytes()).hexdigest()}
    report['rasterization']='native-pixel-font' if cell==10 else 'antialiased'
    report['draw_x_offsets']=draw_offsets
    return report


def fit_texture(name,data,hdr,limit):
    texture=FontTexture(data);alpha=texture.palette[:,3].astype(np.int16)
    frequencies=np.bincount(texture.indices.ravel(),minlength=16)
    choices=[]
    for levels in ([0,51,102,153,204,255],[0,64,128,192,255],[0,85,170,255],[0,85,255],[0,255]):
        allowed=[]
        for value in levels:
            distances=np.abs(alpha-value)
            candidates=np.where(distances==distances.min())[0]
            allowed.append(int(max(candidates,key=lambda i:frequencies[i])))
        allowed=np.array(sorted(set(allowed)),np.int16)
        # Quantize within the low/high coverage classes: don't erase solid
        # strokes just because the original CLUT lacks a 170-alpha entry.
        mapping=np.zeros(16,np.uint8)
        for i,value in enumerate(alpha):
            choices_for_value=allowed[(alpha[allowed]>=128)==(value>=128)]
            mapping[i]=choices_for_value[np.abs(alpha[choices_for_value]-value).argmin()]
        indices=mapping[texture.indices]
        old=alpha[texture.indices];new=alpha[indices]
        # Keep the solid-stroke silhouette and exact fully-transparent pixels.
        if not np.array_equal(old>=128,new>=128):continue
        encoded=texture.encode(indices);packed=compress(encoded,hdr)
        metrics={'requested_levels':levels,'actual_alpha_levels':sorted(set(int(v) for v in alpha[allowed])),
                 'packed_bytes':len(packed),'maximum_alpha_error':int(np.abs(old-new).max()),
                 'mean_alpha_error':float(np.abs(old-new).mean()),'solid_ink_mask_unchanged':True,
                 'opaque_ink_mask_unchanged':bool(np.array_equal(old==255,new==255)),
                 'pixels_changed':int(np.count_nonzero(texture.indices!=indices))}
        choices.append(metrics)
        if len(packed)<=limit:
            need(FontTexture(encoded).mask().tobytes()==new.astype(np.uint8).tobytes(),'quantized alpha readback differs')
            (OUT/(name+'.rmdt')).write_bytes(encoded)
            return encoded,packed,metrics,choices
    (OUT/(name+'_quantization_attempts.json')).write_text(json.dumps(choices,indent=2),encoding='utf8')
    raise ValueError(f'{name}: no acceptable alpha precision fits original image size')


def pack(reports,locations):
    inv=json.loads((INV/'iso_inventory.json').read_text(encoding='utf8'));groups={};by_name={}
    for rep in reports:
        loc=next(x for x in locations if x['name']==rep['name']);by_name[rep['name']]=loc
        row=loc['source'];groups.setdefault((row['cpk'],row['id']),[]).append(rep['name'])
    receipts=[];sizes=[]
    with (ROOT/'3078.iso').open('rb') as stream:
        archives={Path(i['path']).name:Archive(stream,i) for i in inv['files'] if i['path'].endswith('.cpk')}
        for (cpk_name,member_id),names in groups.items():
            a=archives[cpk_name];original=a.extract(str(member_id));out=bytearray(original)
            count=struct.unpack_from('<I',original,8)[0];entries=[struct.unpack_from('<4sIII',original,32+i*32) for i in range(count)]
            replacements={}
            for name in names:
                loc=by_name[name]
                for source,ext in [(loc['source'],'rmd'),(loc['paired'][0],'rmdt')]:
                    replacements[source['entry']]=(name,ext,(OUT/(name+'.'+ext)).read_bytes())
            blobs={}
            for index,(name,ext,data) in sorted(replacements.items()):
                tag,eid,old_size,start=entries[index];end=min([e[3] for e in entries if e[3]>start]+[len(original)])
                hdr=original[start:start+32];packed=compress(data,hdr);old_packed=32+struct.unpack_from('<I',hdr,8)[0]
                if ext=='rmdt' and len(packed)>old_packed:
                    data,packed,metrics,attempts=fit_texture(name,data,hdr,old_packed)
                    replacements[index]=(name,ext,data)
                    rep=next(r for r in reports if r['name']==name)
                    rep['alpha_quantization']=metrics;rep['quantization_attempts']=attempts;rep['unselected_pixels_identical']=False
                need(slz.decompress(packed)==data and decode_slz(packed)[0]==data,'SLZ readback differs')
                row={'name':name,'ext':ext,'entry':index,'old_packed':old_packed,'new_packed':len(packed),'slot':end-start,
                     'old_raw':old_size,'new_raw':len(data),'image_limit_ok':ext!='rmdt' or (len(packed)<=old_packed and len(data)==old_size)}
                sizes.append(row);print(json.dumps(row),flush=True)
                (OUT/f'{name}.{ext}.slz').write_bytes(packed)
                need(row['image_limit_ok'],'image size limit exceeded')
                blobs[index]=packed
            # Only adjacent edited entries may move within their old combined span.
            order=sorted(range(count),key=lambda i:entries[i][3]);groups_here=[];group=[]
            for i in order:
                if i in replacements:group.append(i)
                elif group:groups_here.append(group);group=[]
            if group:groups_here.append(group)
            shifts=[]
            for group in groups_here:
                start=entries[group[0]][3];last=entries[group[-1]][3]
                end=min([e[3] for e in entries if e[3]>last]+[len(original)])
                required=sum(align(len(blobs[i]),16) for i in group)
                need(required<=end-start,f'edited group still exceeds its original span: {required}>{end-start}')
                out[start:end]=bytes(end-start);pos=start
                for i in group:
                    out[pos:pos+len(blobs[i])]=blobs[i]
                    struct.pack_into('<II',out,32+i*32+8,len(replacements[i][2]),pos)
                    shifts.append({'entry':i,'old_offset':entries[i][3],'new_offset':pos});pos+=align(len(blobs[i]),16)
            for i,entry in enumerate(entries):
                    start=entry[3];end=min([e[3] for e in entries if e[3]>start]+[len(original)])
                    if i not in replacements:need(out[start:end]==original[start:end] and out[32+i*32:64+i*32]==original[32+i*32:64+i*32],'unselected resource changed')
                    else:
                        pos=struct.unpack_from('<I',out,32+i*32+12)[0]
                        need(slz.decompress(out,pos)==replacements[i][2],'packed member readback differs')
            need(len(out)==len(original),'member size changed')
            output=f'{cpk_name}_{member_id}.mron';(OUT/output).write_bytes(out)
            receipts.append({'cpk':cpk_name,'id':member_id,'file':output,'iso_offset':a.base+a.members[str(member_id)]['offset'],
                                 'size':len(out),'sha256':hashlib.sha256(out).hexdigest(),'original_sha256':hashlib.sha256(original).hexdigest(),
                                 'internal_shifts':shifts,'unchanged_entries':count-len(replacements),
                                 'entries':[{ 'entry':i,'name':n,'ext':e} for i,(n,e,d) in replacements.items()]})
    (OUT/'compression_report.json').write_text(json.dumps(sizes,indent=2),encoding='utf8')
    (OUT/'patch_regions.json').write_text(json.dumps(receipts,indent=2),encoding='utf8')


def main():
    OUT.mkdir(parents=True,exist_ok=True);rows=json.loads((ROOT/'text/early_v002.json').read_text(encoding='utf8'))
    reports=[]
    for name in dict.fromkeys(r['source'] for r in rows):reports.append(patch_pair(name,[r for r in rows if r['source']==name]))
    (OUT/'resource_report.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),encoding='utf8')
    pack(reports,json.loads((BASE/'locations.json').read_text(encoding='utf8'))['hits'])
    from refresh_v002_font import refresh
    refresh(reports,FUSION)
    (OUT/'resource_report.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),encoding='utf8')


if __name__=='__main__':main()
