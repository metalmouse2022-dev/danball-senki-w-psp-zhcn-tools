"""Make a four-character wide vector face for the title wordmark; pixel fonts are untouched."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'work/images_v007/vendor'))
from fontTools.ttLib import TTFont
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.transformPen import TransformPen
from fontTools import subset
from w_font import ROOT


def main():
    target=ROOT/'work/images_v007/fonts/LogoWide.ttf';target.parent.mkdir(exist_ok=True)
    font=TTFont('fonts/HarmonyOS_Sans_SC_Black.ttf')
    glyphset=font.getGlyphSet();cmap=font.getBestCmap()
    for ch in '纸箱战机':
        name=cmap[ord(ch)]
        pen=TTGlyphPen(glyphset);glyphset[name].draw(TransformPen(pen,(1.32,0,0,1,0,0)))
        font['glyf'][name]=pen.glyph()
        advance,bearing=font['hmtx'][name];font['hmtx'][name]=(round(advance*1.32),round(bearing*1.32))
    options=subset.Options();s=subset.Subsetter(options=options);s.populate(text='纸箱战机');s.subset(font);font.save(target)
    print(str(target))


if __name__=='__main__':main()
