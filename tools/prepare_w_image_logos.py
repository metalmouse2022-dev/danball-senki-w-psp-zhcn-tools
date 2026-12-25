"""Translate the Japanese wordmark while retaining the original W and artwork outside its text area."""
import json
from w_font import ROOT

WORK=ROOT/'work/images_v007'


def main():
    images=[]
    designs=[
        (9,[27,16,142,96],[29,17,140,49],[41,49,132,83],26,6,2,[24,15,12,255],[[132,74,143,85]]),
        (16,[34,12,98,59],[36,14,96,33],[43,33,96,53],13,2,1,[148,148,148,255],[]),
        (17,[52,10,118,60],[54,12,116,32],[60,32,116,52],14,2,1,[24,15,12,255],[]),
        (18,[54,7,123,54],[56,9,121,28],[64,28,117,48],14,2,1,[24,15,12,255],[]),
        (19,[54,7,123,54],[56,9,121,28],[64,28,117,48],14,2,1,[24,15,12,255],[]),
    ]
    for uid,erase,top,bottom,size,tracking,stroke,color,protect in designs:
        edits=[{'id':f'logo{uid}_erase','ja':'ダンボール戦機 ダブル','zh':'','rect':erase,
                'background':'logo','gray_only':uid==16,'protect':protect}]
        for i,(text,rect) in enumerate([('纸箱',top),('战机',bottom)]):
            edits.append({'id':f'logo{uid}_{i}','ja':'Japanese title wordmark','zh':text,'rect':rect,
                          'background':'preserve','size':size,'min_size':size,'italic':True,'tracking':-2,
                          'font_override':'fonts/LogoWide.ttf',
                          'stroke':stroke,'stroke_color':[255,255,255,255],'color':color,'protect':protect,
                          'hard_edges':uid==9,
                          'translation_source':'game_title'})
        if uid in (18,19):
            edits.append({'id':f'icon{uid}_caption','ja':'ダウンロードデータ' if uid==18 else 'インストールデータ',
                          'zh':'下载数据' if uid==18 else '安装数据','rect':[5,61,141,80],
                          'background':'inpaint','gray_spread':35,'size':14,'min_size':12,'italic':True,
                          'stroke':1,'shadow':1,'hard_edges':False})
        images.append({'uid':uid,'edits':edits})
    (WORK/'edit_parts/logos.json').write_text(json.dumps(images,ensure_ascii=False,indent=2),encoding='utf8')
    print('logos',len(images))


if __name__=='__main__':main()
