"""Render actual v002 glyph/text resources, not screenshots of a running game."""
import json
from PIL import Image,ImageDraw,ImageFont
from w_font import ROOT,Rmd,FontTexture,glyphs
from build_w_sample import FACE


def raster(name,mid,original=False):
    folder=ROOT/('work/early_v002' if original else 'work/sample_v002')
    r=Rmd((folder/(name+'.rmd')).read_bytes());t=FontTexture((folder/(name+'.rmdt')).read_bytes());gg=glyphs(r,t)
    gname='main_1000_7' if r.cell==14 else 'main_1000_13';gb=ROOT/'work/font_probe_v001'
    g=glyphs(Rmd((gb/(gname+'.rmd')).read_bytes()),FontTexture((gb/(gname+'.rmdt')).read_bytes()))
    off=next(off for ident,off,_,_ in r.messages() if ident==mid);canvas=Image.new('L',(480,100));x=y=0;maxx=0
    for tok in r.tokens(off):
        if tok[0]=='g':
            item=gg[tok[1]-301] if tok[1]>=301 else g[tok[1]-1]
            canvas.paste(item['bitmap'],(x,y));x+=item['advance'];maxx=max(maxx,x)
        elif tok[1]==0:x=0;y+=22
    return canvas.crop((0,0,maxx,max(y+16,16)))


def main():
    rows=json.loads((ROOT/'text/early_v002.json').read_text(encoding='utf8'))
    image=Image.new('RGB',(1100,1200),(22,31,47));d=ImageDraw.Draw(image)
    ui=ImageFont.truetype(str(FACE),19);small=ImageFont.truetype(str(FACE),15)
    d.text((24,16),'纸箱战机 W · v002 · 截图指定文字（离线资源读回，非游戏截图）',font=ui,fill='white')
    y=62
    for row in rows:
        bm=raster(row['source'],row['message_id']);scale=3
        d.text((24,y),str(row['message_id'])+'  '+row['zh'].replace('\n',' / '),font=small,fill=(121,212,209))
        y+=28
        bm=bm.resize((bm.width*scale,bm.height*scale),Image.Resampling.NEAREST)
        image.paste((245,247,250),(24,y),bm)
        y+=bm.height+18
    image.crop((0,0,1100,y+12)).save(ROOT/'work/sample_v002/preview.png')
    # Side-by-side retained glyphs expose the quantization tradeoff for review.
    names=['main_1100_12','main_1100_14','ins_49080_2','ins_49080_13']
    comparison=Image.new('RGB',(1100,360),(25,31,40));dc=ImageDraw.Draw(comparison)
    for n,name in enumerate(names):
        dc.text((10,n*90),name+' : original / quantized',fill='white')
        for original,yy in [(True,n*90+20),(False,n*90+52)]:
            folder=ROOT/('work/early_v002' if original else 'work/sample_v002')
            r=Rmd((folder/(name+'.rmd')).read_bytes());t=FontTexture((folder/(name+'.rmdt')).read_bytes());gg=glyphs(r,t)
            for i in range(min(14,len(gg))):
                bm=gg[i]['bitmap'].resize((gg[i]['bitmap'].width*2,gg[i]['bitmap'].height*2),Image.Resampling.NEAREST)
                comparison.paste((240,242,245),(i*65+10,yy),bm)
    comparison.save(ROOT/'work/sample_v002/alpha_comparison.png')
    reports=json.loads((ROOT/'work/sample_v002/resource_report.json').read_text(encoding='utf8'))
    inherited=[(r['name'],m) for r in reports if r.get('inherited_font_refresh') for m in r['messages']]
    refreshed=Image.new('RGB',(780,75+len(inherited)*48),(22,31,47));dr=ImageDraw.Draw(refreshed)
    dr.text((20,15),'v002 · 继承词条的 Fusion Pixel 10px 离线回读',font=ui,fill='white')
    for n,(name,msg) in enumerate(inherited):
        y=65+n*48;dr.text((20,y),msg['zh'],font=small,fill=(121,212,209))
        bm=raster(name,msg['message_id']);bm=bm.resize((bm.width*3,bm.height*3),Image.Resampling.NEAREST)
        refreshed.paste((245,247,250),(220,y),bm)
    refreshed.save(ROOT/'work/sample_v002/inherited_fusion_preview.png')


if __name__=='__main__':main()
