"""Check selected font pairs and render numbered glyph evidence sheets."""
import json
from pathlib import Path
from PIL import Image,ImageDraw
from w_font import ROOT,FontTexture,Rmd,glyphs,GLOBAL_CHARS,text_preview,need

BASE=ROOT/'work/font_probe_v001'


def sheet(glyph_list,path):
    cellw,cellh,cols=86,86,12
    image=Image.new('RGB',(cols*cellw,((len(glyph_list)+cols-1)//cols)*cellh),(28,34,42))
    draw=ImageDraw.Draw(image)
    for n,g in enumerate(glyph_list):
        x,y=n%cols*cellw,n//cols*cellh
        bm=g['bitmap']; bm=bm.resize((bm.width*4,bm.height*4),Image.Resampling.NEAREST)
        image.paste((245,245,245),(x+2,y+3),bm)
        draw.text((x+3,y+65),str(g['index']),fill=(140,195,230))
    image.save(path)


def main():
    report=[]
    for row in json.loads((BASE/'pairs.json').read_text(encoding='utf8')):
        name=row['name'];r=Rmd((BASE/(name+'.rmd')).read_bytes());t=FontTexture((BASE/(name+'.rmdt')).read_bytes())
        need(t.encode(t.indices)==t.data,'texture lossless roundtrip failed')
        gg=glyphs(r,t)
        if name in ['main_1000_7','main_1000_13']:
            sheet(gg,BASE/(name+'_numbered.png'))
        if name in ['main_1000_89','main_1000_99']:
            sheet(gg[:108],BASE/(name+'_first108.png'))
        if r.msg_count:
            lines=[{'id':mid,'text':text_preview(r,off,{}),'offset':off,'width':w,'height':h}
                   for mid,off,w,h in r.messages()]
            (BASE/(name+'_messages.json')).write_text(json.dumps(lines,ensure_ascii=False,indent=2),encoding='utf8')
        report.append({'name':name,'glyphs_checked':len(gg),'cell':r.cell,'texture_bytes':len(t.data),'roundtrip':True})
    # Real malformed input case: image metadata cannot declare more bytes than exist.
    bad=bytearray(t.data);bad[0x160]^=1
    try:FontTexture(bytes(bad))
    except ValueError:reject=True
    else:raise AssertionError('bad image size not rejected')
    (BASE/'font_validation.json').write_text(json.dumps({'pairs':report,'bad_size_rejected':reject},indent=2),encoding='utf8')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
