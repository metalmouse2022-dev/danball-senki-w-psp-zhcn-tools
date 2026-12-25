"""Deterministic native-palette text replacement inside reviewed image rectangles."""
from pathlib import Path
import json
import io
import sys
from functools import lru_cache
import numpy as np
import cv2
from PIL import Image,ImageDraw,ImageFont
from w_font import ROOT,need
from w_aif import Aif

WORK=ROOT/'work/images_v007'
FONTS=Path('fonts')
sys.path.insert(0,str(WORK/'vendor'))


@lru_cache(None)
def face(path,size):
    return ImageFont.truetype(path,size)


@lru_cache(None)
def coverage(path):
    from fontTools.ttLib import TTFont
    with TTFont(path,lazy=True) as font:return set(font.getBestCmap())


def word(text,size,pixel=False,italic=False,stroke=0,shadow=0,color=(255,255,255,255),hard_edges=False,stroke_color=(0,0,0,255),tracking=0,font_override=None):
    if '\n' in text:
        rows=[word(line,size,pixel,italic,stroke,shadow,color,hard_edges,stroke_color) for line in text.split('\n')]
        gap=3
        canvas=Image.new('RGBA',(max(r.width for r in rows),sum(r.height for r in rows)+gap*(len(rows)-1)))
        y=0
        for r in rows:canvas.alpha_composite(r,(0,y));y+=r.height+gap
        return canvas
    if tracking and len(text)>1:
        chars=[word(c,size,pixel,italic,stroke,shadow,color,hard_edges,stroke_color,font_override=font_override) for c in text]
        canvas=Image.new('RGBA',(sum(c.width for c in chars)+tracking*(len(chars)-1),max(c.height for c in chars)))
        x=0
        for c in chars:canvas.alpha_composite(c,(x,0));x+=c.width+tracking
        return canvas
    path=(FONTS/'像素字体'/f'Fusion-Pixel_{size}px_等宽_简体_v2026.11.10.ttf' if pixel else
          FONTS/'普通字体/HarmonyOS_Sans_SC_Black.ttf')
    if font_override:
        need(not pixel,'native pixel faces cannot be replaced or transformed')
        path=WORK/font_override
    missing=[c for c in text if not c.isspace() and ord(c) not in coverage(str(path))]
    need(not missing,f'missing image glyphs in {path.name}: {missing}')
    font=face(str(path),size)
    box=font.getbbox(text)
    w=max(1,box[2]-min(0,box[0]));h=max(1,box[3]-min(0,box[1]))
    canvas=Image.new('RGBA',(w+size*2,h+size*2))
    draw=ImageDraw.Draw(canvas)
    if shadow:
        draw.text((size+shadow,size+shadow),text,font=font,anchor='lt',fill=(0,0,0,255),stroke_width=stroke,stroke_fill=(0,0,0,255))
    draw.text((size,size),text,font=font,anchor='lt',fill=color,stroke_width=stroke,stroke_fill=stroke_color)
    box=canvas.getbbox()
    if box is None:return Image.new('RGBA',(1,1))
    canvas=canvas.crop(box)
    if italic:
        need(not pixel,'pixel fonts must never be transformed')
        shift=int(np.ceil(canvas.height*.22))
        canvas=canvas.transform((canvas.width+shift,canvas.height),Image.Transform.AFFINE,
                                (1,.22,-shift,0,1,0),resample=Image.Resampling.BICUBIC)
    if hard_edges:
        rgba=np.array(canvas)
        visible=rgba[:,:,3]>=112
        light=rgba[:,:,:3].mean(2)>=112
        rgba[:]=0
        high,low=(color,stroke_color) if sum(color[:3])>=sum(stroke_color[:3]) else (stroke_color,color)
        rgba[visible&light]=high
        rgba[visible&~light]=low
        canvas=Image.fromarray(rgba)
    return canvas


def palette_map(rgba,palette):
    flat=rgba.reshape(-1,4)
    unique,inverse=np.unique(flat,axis=0,return_inverse=True)
    def vector(a):
        a=a.astype(np.float32)
        return np.concatenate((a[:,:3]*a[:,3:4]/255,a[:,3:4]*1.5),axis=1)
    a,b=vector(unique),vector(palette)
    mapping=np.empty(len(unique),np.uint8)
    for start in range(0,len(unique),2048):
        distances=((a[start:start+2048,None]-b[None])**2).sum(2)
        mapping[start:start+2048]=distances.argmin(1)
    return mapping[inverse].reshape(rgba.shape[:2])


def paint(original,edits):
    height,width=original.shape[:2]
    out=original.copy()
    allowed=np.zeros(original.shape[:2],bool)
    protected=np.zeros_like(allowed)
    logs=[]
    for edit in edits:
        x0,y0,x1,y1=edit['rect'];need(0<=x0<x1<=width and 0<=y0<y1<=height,'edit outside image')
        region=out[y0:y1,x0:x1].copy()
        mode=edit.get('background','transparent')
        if mode=='transparent':region[:]=[0,0,0,0]
        elif mode=='black':region[:]=[0,0,0,255]
        elif mode=='solid':region[:]=edit['background_color']
        elif mode=='edges':
            # Local horizontal interpolation retains the existing panel gradient.
            left=original[y0:y1,max(0,x0-1):max(0,x0-1)+1].astype(np.float32)
            right=original[y0:y1,min(width-1,x1):min(width-1,x1)+1].astype(np.float32)
            t=np.linspace(0,1,x1-x0,dtype=np.float32)[None,:,None]
            region[:]=np.rint(left*(1-t)+right*t).astype(np.uint8)
        elif mode in ('template','template_text'):
            template=np.asarray(Image.open(WORK/edit['template']).convert('RGBA'))
            if mode=='template':region[:]=template[y0:y1,x0:x1]
            else:
                rgb=region[:,:,:3]
                seed=((rgb.max(2)-rgb.min(2)<60)&(rgb.max(2)>75)).astype(np.uint8)
                radius=edit.get('erase_radius',4)
                mask=cv2.dilate(seed,np.ones((2*radius+1,2*radius+1),np.uint8))>0
                region[mask]=template[y0:y1,x0:x1][mask]
        elif mode=='inpaint':
            rgb=region[:,:,:3]
            if edit.get('ink')=='dark':mask=((rgb.max(2)<110)&(region[:,:,3]>0)).astype(np.uint8)
            else:mask=((rgb.max(2)-rgb.min(2)<edit.get('gray_spread',85))&(rgb.max(2)>135)&(region[:,:,3]>0)).astype(np.uint8)
            mask=cv2.dilate(mask,np.ones((3,3),np.uint8))
            for a,b,c,d in edit.get('protect',[]):
                mask[max(0,b-y0):min(y1-y0,d-y0),max(0,a-x0):min(x1-x0,c-x0)]=0
            restored=cv2.inpaint(rgb,mask,3,cv2.INPAINT_TELEA)
            region[mask>0,:3]=restored[mask>0]
        elif mode in ('clean_row','clean_template'):
            rgb=region[:,:,:3]
            if edit.get('ink')=='dark':seed=(rgb.max(2)<115).astype(np.uint8)
            elif edit.get('ink')=='cyan':seed=((rgb[:,:,1]>120)&(rgb[:,:,2]>150)).astype(np.uint8)
            elif edit.get('ink')=='bright':seed=(rgb.max(2)>155).astype(np.uint8)
            else:seed=((rgb.max(2)-rgb.min(2)<70)&(rgb.max(2)>75)).astype(np.uint8)
            border_seed=((rgb.min(2)>140)&(rgb.max(2)-rgb.min(2)<120)).astype(np.uint8)
            opened=cv2.morphologyEx(border_seed,cv2.MORPH_OPEN,np.ones((1,max(20,round((x1-x0)*.8))),np.uint8))
            _,component,stats,_=cv2.connectedComponentsWithStats(opened,8)
            line=np.isin(component,[i for i,s in enumerate(stats[1:],1) if s[3]<=3]).astype(np.uint8)
            line=cv2.dilate(line,np.ones((3,1),np.uint8))
            seed[line>0]=0
            radius=edit.get('erase_radius',2)
            mask=cv2.dilate(seed,np.ones((2*radius+1,2*radius+1),np.uint8))
            mask[line>0]=0
            protected[y0:y1,x0:x1]|=line>0
            if mode=='clean_template':
                template=np.asarray(Image.open(WORK/edit['template']).convert('RGBA'))
                restored=template[y0:y1,x0:x1].copy()
            else:
                restored=region.copy()
                for yy,row in enumerate(rgb):
                    if edit.get('ink')=='dark':good=row.max(1)>160
                    elif edit.get('saturated_background'):good=(row.max(1)-row.min(1))>25
                    else:good=(row[:,2].astype(int)-row[:,0].astype(int))>18
                    clean=good&(mask[yy]==0)
                    chosen=row[clean] if clean.any() else row[good] if good.any() else row[row.max(1)<120]
                    if len(chosen)==0:chosen=row
                    restored[yy,:,:3]=np.median(chosen,axis=0).astype(np.uint8)
                if edit['id'].endswith('_title'):
                    template=np.asarray(Image.open(WORK/edit['template']).convert('RGBA'))
                    cutoff=max(0,min(y1,17)-y0)
                    restored[:cutoff]=template[y0:y0+cutoff,x0:x1]
            region[mask>0]=restored[mask>0]
        elif mode=='logo':
            rgb=region[:,:,:3]
            if edit.get('gray_only'):
                seed=((rgb.max(2)-rgb.min(2)<25)&(rgb.max(2)<210)&(region[:,:,3]>128)).astype(np.uint8)
            else:
                seed=((rgb[:,:,0]>=rgb[:,:,1])&(rgb[:,:,0]>=rgb[:,:,2])&(rgb.max(2)<120)&(region[:,:,3]>128)).astype(np.uint8)
            mask=cv2.dilate(seed,np.ones((7,7),np.uint8))
            mask&=((rgb[:,:,0].astype(int)+55>rgb[:,:,2])|(seed>0)).astype(np.uint8)
            restored=cv2.inpaint(rgb,mask,5,cv2.INPAINT_TELEA)
            alpha=cv2.inpaint(region[:,:,3],mask,5,cv2.INPAINT_TELEA)
            region[mask>0,:3]=restored[mask>0]
            region[mask>0,3]=alpha[mask>0]
        else:need(mode=='preserve','unknown background treatment')
        layer=Image.fromarray(region)
        if edit.get('zh'):
            tx0,ty0,tx1,ty1=edit.get('text_rect',edit['rect'])
            pixel=edit.get('pixel',False)
            size=edit['size']
            candidates=[size] if pixel else range(size,max(3,edit.get('min_size',size-6))-1,-1)
            glyph=None
            for point in candidates:
                candidate=word(edit['zh'],point,pixel,edit.get('italic',False),edit.get('stroke',0),
                               edit.get('shadow',0),tuple(edit.get('color',[255,255,255,255])),edit.get('hard_edges',False),
                               tuple(edit.get('stroke_color',[0,0,0,255])),edit.get('tracking',0),edit.get('font_override'))
                if candidate.width<=tx1-tx0 and candidate.height<=ty1-ty0:
                    glyph=candidate;break
            need(glyph is not None,f"text does not fit: {edit.get('id')} {edit['zh']}")
            x=tx0-x0+(tx1-tx0-glyph.width)//2
            y=ty0-y0+(ty1-ty0-glyph.height)//2
            if edit.get('align')=='left':x=tx0-x0
            if edit.get('align')=='right':x=tx1-x0-glyph.width
            if edit.get('valign')=='top':y=ty0-y0
            if edit.get('valign')=='bottom':y=ty1-y0-glyph.height
            layer.alpha_composite(glyph,(x,y))
            logs.append({'id':edit.get('id'),'ja':edit.get('ja'),'zh':edit['zh'],'point_size':point,
                         'ink_size':list(glyph.size),'rect':edit['rect']})
        out[y0:y1,x0:x1]=np.asarray(layer)
        allowed[y0:y1,x0:x1]=True
        for a,b,c,d in edit.get('protect',[]):protected[b:d,a:c]=True
        if edit.get('protect_mask'):
            mask=np.asarray(Image.open(WORK/edit['protect_mask']).convert('L'))>0
            need(mask.shape==protected.shape,'English protection mask shape differs')
            protected|=mask
    out[protected]=original[protected]
    need(np.array_equal(out[~allowed],original[~allowed]),'pixels outside edit regions changed')
    return out,allowed,protected,logs


def encode_painted(texture,out,allowed,protected):
    original=texture.rgba
    if texture.indices is not None:
        indices=texture.indices.copy()
        changed=allowed&~protected
        indices[changed]=palette_map(out,texture.palette)[changed]
        encoded=texture.encode_indices(indices)
    else:
        encoded=texture.encode_rgba32(out)
    decoded=Aif(encoded)
    need(np.array_equal(decoded.rgba[~allowed],original[~allowed]),'native outside pixels changed')
    need(np.array_equal(decoded.rgba[protected],original[protected]),'protected English/icon pixels changed')
    need(len(encoded)==len(texture.raw),'native image resource size changed')
    return encoded,decoded.image()


def apply(raw,edits):
    if raw.startswith(b'\x89PNG'):
        source=Image.open(io.BytesIO(raw));original=np.array(source.convert('RGBA'))
        out,allowed,protected,logs=paint(original,edits)
        image=Image.fromarray(out)
        output=io.BytesIO();image.convert(source.mode).save(output,format='PNG',optimize=True,compress_level=9)
        encoded=output.getvalue();decoded=np.array(Image.open(io.BytesIO(encoded)).convert('RGBA'))
        need(np.array_equal(decoded[~allowed],original[~allowed]),'PNG outside pixels changed')
        need(np.array_equal(decoded[protected],original[protected]),'PNG protected pixels changed')
        need(len(encoded)<=len(raw),'PNG exceeds original size')
        return encoded,image,logs
    texture=Aif(raw)
    out,allowed,protected,logs=paint(texture.rgba,edits)
    encoded,image=encode_painted(texture,out,allowed,protected)
    return encoded,image,logs


def main():
    (WORK/'edited_raw').mkdir(exist_ok=True);(WORK/'edited_png').mkdir(exist_ok=True)
    manifest=json.loads((WORK/'edits.json').read_text('utf8'))
    results=[];errors=[]
    for item in manifest['images']:
        uid=item['uid'];raw=(WORK/'raw'/f'{uid:04d}.bin').read_bytes()
        try:
            encoded,image,logs=apply(raw,item['edits'])
            (WORK/'edited_raw'/f'{uid:04d}.bin').write_bytes(encoded)
            image.save(WORK/'edited_png'/f'{uid:04d}.png')
            results.append({'uid':uid,'edits':logs,'raw_size':len(encoded),'outside_pixels_unchanged':True,'protected_pixels_unchanged':True})
        except ValueError as error:errors.append({'uid':uid,'error':str(error)})
    composite_path=WORK/'composite_edits.json'
    if composite_path.exists():
        for group in json.loads(composite_path.read_text('utf8')):
            try:
                textures=[Aif((WORK/'raw'/f'{uid:04d}.bin').read_bytes()) for uid in group['uids']]
                source=np.concatenate([t.rgba for t in textures],axis=0)
                out,allowed,protected,logs=paint(source,group['edits'])
                offset=0
                for uid,tex in zip(group['uids'],textures):
                    part=slice(offset,offset+tex.height)
                    encoded,image=encode_painted(tex,out[part],allowed[part],protected[part])
                    (WORK/'edited_raw'/f'{uid:04d}.bin').write_bytes(encoded)
                    image.save(WORK/'edited_png'/f'{uid:04d}.png')
                    results.append({'uid':uid,'composite':group['uids'],'edits':logs,'raw_size':len(encoded),
                                    'outside_pixels_unchanged':True,'protected_pixels_unchanged':True})
                    offset+=tex.height
            except ValueError as error:errors.append({'uids':group['uids'],'error':str(error)})
    (WORK/'render_report.json').write_text(json.dumps({'images':results,'errors':errors},ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'rendered':len(results),'failed':len(errors),'errors':errors},ensure_ascii=False))


if __name__=='__main__':main()
