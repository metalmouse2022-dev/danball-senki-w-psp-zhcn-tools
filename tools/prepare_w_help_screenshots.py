"""Localize readable UI headings/callouts in gameplay-help screenshots.

Microscopic sample chat and unidentifiable incidental text are retained; art and
design/reference pages are outside the user's requested scope.
"""
import json
from pathlib import Path
import numpy as np
import cv2
from PIL import Image
from w_font import ROOT,need

WORK=ROOT/'work/images_v007'


def main():
    # Native rectangles were checked against the source help images and OCR evidence.
    rows={
        2608:[([199,114,264,130],'リペアキットS','修理包',{'suffix':1,'align':'right'})],
        2610:[([218,52,263,70],'大空ヒロ','大空弘',{}),([228,104,259,116],'大空ヒロ','大空弘',{})],
        2612:[([123,15,190,32],'カスタマイズ','改装',{})],
        2616:[([122,11,169,27],'リザルト','战斗结果',{}),([196,90,277,106],'メンテナンスポイント','保养点数',{})],
        2618:[([122,11,169,27],'リザルト','战斗结果',{}),([220,35,255,49],'大空ヒロ','大空弘',{})],
        2620:[([179,87,293,104],'LBXを選択してメンテ','选定后保养',{'prefix':3,'cut_x':210,'align':'left'}),
              ([123,11,186,26],'メンテナンス','保养',{})],
        2622:[([179,103,244,119],'メンテナンス','保养',{})],
        2632:[([178,99,223,117],'パーティ','队伍',{})],
        2634:[([192,113,254,130],'LBXのへんこう','更换',{'prefix':3,'cut_x':218,'align':'left'}),
              ([279,92,312,107],'さくせん','战术',{})],
        2636:[([309,56,359,70],'コアボックスサイズ','核心槽大小',{}),
              ([308,71,360,84],'コアスロット数','核心槽数',{}),([297,39,335,52],'コアパーツ','核心零件',{})],
        2638:[([178,92,243,109],'カスタマイズ','改装',{})],
        2640:[([194,79,247,93],'ウォーリアー','战士',{})],
        2642:[([230,117,279,132],'コアパーツ','核心零件',{}),
              ([165,27,213,42],'ウォーリアー','战士',{}),([165,41,213,55],'ウォーリアー','战士',{}),
              ([165,55,213,68],'ウォーリアー','战士',{})],
        2644:[([303,63,357,77],'コアボックスサイズ','核心槽大小',{}),
              ([303,77,359,91],'コアスロット数','核心槽数',{})],
        2646:[([202,39,298,55],'シーカーボード','搜寻者公告板',{})],
        2648:[([128,15,214,32],'シーカーボード','搜寻者公告板',{}),([143,46,185,59],'タイムライン','时间线',{}),
              ([140,63,181,77],'タグリスト','标签列表',{}),([142,81,194,94],'クエストリスト','任务列表',{})],
        2650:[([138,17,259,37],'シーカーボード','搜寻者公告板',{}),([157,60,229,77],'クエストリスト','任务列表',{})],
        2652:[([122,12,190,29],'カスタマイズ','改装',{})],
        2654:[([172,51,239,68],'装甲カスタム','装甲改装',{}),([278,51,324,68],'ニクぬき','减重',{})],
        2656:[([172,51,239,68],'装甲カスタム','装甲改装',{}),([262,51,329,68],'パテもり','加厚',{})],
        2658:[([224,87,281,100],'デフォルトカラー','默认配色',{})],
        2684:[([129,13,190,28],'カスタマイズ','改装',{})],
        2692:[([123,13,190,28],'コアカスタム','核心改装',{}),
              ([288,81,331,94],'コアスロット数','核心槽数',{})],
        2696:[([178,106,224,120],'トライデント','三叉戟',{}),([226,76,272,90],'ライトスピア','光之长矛',{})]
    }
    images=[]
    for uid,items in rows.items():
        rgba=np.asarray(Image.open(WORK/'png'/f'{uid:04d}.png').convert('RGBA'))
        edits=[]
        for i,(rect,ja,zh,options) in enumerate(items):
            e={'id':f'screenshot{uid}_{i}','ja':ja,'zh':zh,'rect':rect,'background':'clean_row','erase_radius':2,
               'saturated_background':True,'size':8,'min_size':8,'pixel':True,'ink':'bright',
               'translation_source':'reviewed_help_callout'}
            e.update({k:v for k,v in options.items() if k not in ('prefix','suffix','cut_x')})
            if 'prefix' in options or 'suffix' in options:
                x,y,u,v=rect;rgb=rgba[y:v,x:u,:3]
                seed=((rgb.max(2)-rgb.min(2)<80)&(rgb.min(2)>100)).astype(np.uint8)
                _,_,stats,_=cv2.connectedComponentsWithStats(seed,8)
                components=sorted([s for s in stats[1:] if s[3]>(v-y)*.3 and s[4]>4],key=lambda s:s[0])
                n=options.get('prefix',options.get('suffix'))
                selected=components[:n] if 'prefix' in options else components[-n:]
                need(len(selected)==n,'cannot isolate callout English')
                left=max(x,x+min(int(s[0]) for s in selected)-1)
                right=min(u,x+max(int(s[0]+s[2]) for s in selected)+1)
                if 'cut_x' in options:
                    if 'prefix' in options:left=x;right=options['cut_x']
                    else:left=options['cut_x'];right=u
                e['protect']=[[left,y,right,v]]
                if 'prefix' in options:e['rect']=[right,y,u,v]
                else:e['rect']=[x,y,left,v]
            edits.append(e)
        images.append({'uid':uid,'edits':edits})
    (WORK/'edit_parts/help_screenshots.json').write_text(json.dumps(images,ensure_ascii=False,indent=2),encoding='utf8')
    print('help screenshot images',len(images),'labels',sum(len(x['edits']) for x in images))


if __name__=='__main__':main()
