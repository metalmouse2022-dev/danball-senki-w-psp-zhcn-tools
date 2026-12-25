"""Restore a shared chapter background and replace only Japanese caption regions."""
from pathlib import Path
import json
import numpy as np
import cv2
import warnings
from PIL import Image
from w_font import ROOT

WORK=ROOT/'work/images_v007'
UIDS=[2722]+list(range(2724,2734))


def main():
    stack=np.stack([np.asarray(Image.open(WORK/'png'/f'{u:04d}.png').convert('RGBA')) for u in UIDS])
    candidates=[]
    for source in stack:
        rgb=source[:,:,:3]
        text=((rgb.max(2)-rgb.min(2)<50)&(rgb.max(2)>75)).astype(np.uint8)
        text=cv2.dilate(text,np.ones((9,9),np.uint8)).astype(bool)
        value=rgb.astype(np.float32);value[text]=np.nan;candidates.append(value)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',RuntimeWarning)
        clean=np.nanmedian(np.stack(candidates),axis=0)
    missing=np.isnan(clean).any(2)
    clean=np.nan_to_num(clean).astype(np.uint8)
    clean=cv2.inpaint(clean,missing.astype(np.uint8),5,cv2.INPAINT_TELEA)
    bg=np.concatenate([clean,np.full((*clean.shape[:2],1),255,np.uint8)],axis=2)
    area=np.zeros(missing.shape,np.uint8);area[86:163,65:440]=1
    mask=(missing&(area>0)).astype(np.uint8)
    bg[:,:,3]=255
    (WORK/'templates').mkdir(exist_ok=True)
    Image.fromarray(bg).save(WORK/'templates/chapter_blue.png')
    titles={2724:'『踏上世界之旅』',2726:'『龙塔重逢』',2727:'『潜入欧米伽戴因』',
            2728:'『阿尔忒弥斯漫长的一天』',2730:'『探测者的真面目』',2731:'『拯救总统！』',
            2732:'『宇宙中的小战士们』',2733:'『完美世界』'}
    images=[]
    for uid in UIDS:
        edits=[{'id':f'chapter{uid}_ruby','ja':'だい／しょう','zh':'','rect':[72,87,158,97],
                'background':'template_text','template':'templates/chapter_blue.png','erase_radius':2}]
        style={'background':'template_text','template':'templates/chapter_blue.png','size':26,'min_size':26,
               'italic':True,'stroke':1,'shadow':1,'hard_edges':False,'translation_source':'reviewed_chapter_title'}
        if uid in titles:
            rgba=stack[UIDS.index(uid)]
            ink=(rgba[130:160,:,:3].min(2)>190)&(rgba[130:160,:,:3].max(2)-rgba[130:160,:,:3].min(2)<45)
            yy,xx=np.where(ink)
            rect=[min(60,max(40,int(xx.min())-5)),119,max(420,min(440,int(xx.max())+7)),163]
            edits.append(dict(style,id=f'chapter{uid}_title',ja='original chapter title',zh=titles[uid],
                              rect=rect,text_rect=[rect[0],129,rect[2],161]))
        elif uid==2722:
            edits.append(dict(style,id='chapter1_suffix',ja='の反乱',zh='的叛乱',rect=[234,119,323,163],
                              text_rect=[234,129,323,161],size=26,min_size=26,align='left',protect=[[159,129,234,161]]))
        elif uid==2725:
            edits.append(dict(style,id='chapter3_suffix',ja='シティ大捜査線』',zh='市大搜查线』',rect=[154,119,385,163],
                              text_rect=[154,129,385,161],align='left',protect=[[123,129,155,161]]))
        elif uid==2729:
            edits.append(dict(style,id='chapter7_prefix',ja='戦慄の',zh='战栗的',rect=[112,119,207,163],
                              text_rect=[112,129,207,161],size=26,min_size=26,align='right',protect=[[207,129,280,161]]))
            edits.append(dict(style,id='chapter7_suffix',ja='キラー』',zh='杀手』',rect=[280,119,395,163],
                              text_rect=[280,129,395,161],align='left',protect=[[207,129,280,161]]))
        images.append({'uid':uid,'edits':edits})
    (WORK/'edit_parts/chapters.json').write_text(json.dumps(images,ensure_ascii=False,indent=2),encoding='utf8')
    print('chapter cards',len(images))


if __name__=='__main__':main()
