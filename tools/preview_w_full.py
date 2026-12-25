"""Render the final title and shop glyph resources for offline review."""
import struct
import argparse

from PIL import Image, ImageDraw, ImageFont
from build_w_full import ROOT, WORK, Archive, Rmd, FontTexture, glyphs, slz, snapshot


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--revision',choices=('v003','v004','v005'),default='v003')
    args=parser.parse_args()
    iso=ROOT/f'build/NPJH50618_zhCN_full_{args.revision}.iso'
    work=ROOT/('work/full_'+args.revision)
    native = args.revision == 'v005'
    canvas=Image.new('RGB',((650 if native else 1000),1400),(22,31,47))
    draw=ImageDraw.Draw(canvas)
    ui=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',18)
    title = f'{args.revision} 原尺寸像素预览 · 点阵按 1:1 显示' if native else f'{args.revision} 字库回读预览 · 游戏内排版待实机检查'
    draw.text((20,15),title,font=ui,fill='white')
    cases=[('main','1100',12,[33200,33201,33202,33203]),('ins','49080',2,[55751])]
    if args.revision in ('v004', 'v005'):
        cases += [('ins','49080',2,[55733]),('ins','6501',10,[19061]),('ins','6580',6,[19000])]
    y=60
    with iso.open('rb') as f:
        files,_=snapshot(f,iso.stat().st_size)
        for kind,member,index,ids in cases:
            path='/PSP_GAME/USRDIR/DA2File_psp'+('_ins' if kind=='ins' else '')+'.cpk'
            r=files[path];a=Archive(f,dict(path=path,lba=r.lba,size=r.size));data=a.extract(member)
            entries=[struct.unpack_from('<4sIII',data,32+i*32) for i in range(struct.unpack_from('<I',data,8)[0])]
            font=Rmd(slz.decompress(data,entries[index][3]))
            ti=next(i for i,e in enumerate(entries) if e[:2]==(b'TDMR',entries[index][1]))
            texture=FontTexture(slz.decompress(data,entries[ti][3]));local=glyphs(font,texture)
            stem='main_1000_7' if font.cell==14 else 'main_1000_13'
            p=ROOT/'work/font_probe_v001'
            global_=glyphs(Rmd((p/(stem+'.rmd')).read_bytes()),FontTexture((p/(stem+'.rmdt')).read_bytes()))
            for mid in ids:
                off=next(off for ident,off,w,h in font.messages() if ident==mid)
                bm=Image.new('L',(480,100));x=yy=right=0
                for t in font.tokens(off):
                    if t[0]=='g':
                        g=local[t[1]-301] if t[1]>=301 else global_[t[1]-1]
                        tile=g['bitmap']
                        if args.revision=='v004':
                            tile=tile.resize((font.cell,font.cell),Image.Resampling.NEAREST)
                        if native:
                            assert tile.size == (font.cell, font.cell), (member,mid,tile.size,font.cell)
                        bm.paste(tile,(x,yy));x+=g['advance'];right=max(right,x)
                    elif t[1]==0:x=0;yy+=22
                draw.text((20,y),f'{kind}/{member}/{index}  消息 {mid}',font=ui,fill=(125,212,209));y+=30
                bm=bm.crop((0,0,right,yy+18))
                if not native:
                    bm=bm.resize((bm.width*3,bm.height*3),Image.Resampling.NEAREST)
                canvas.paste((245,245,250),(20,y),bm);y+=bm.height+20
    result = canvas.crop((0,0,canvas.width,y))
    result.save(work/'preview.png')
    if native:
        result.resize((result.width * 3, result.height * 3), Image.Resampling.NEAREST).save(work/'preview_zoom3.png')


if __name__=='__main__':main()
