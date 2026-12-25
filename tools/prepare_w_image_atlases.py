"""Reviewed Japanese-only replacements for the remaining native UI atlas frames."""
from pathlib import Path
import json
from PIL import Image
import numpy as np
from prepare_w_image_edits import large_label
from w_font import ROOT

WORK=ROOT/'work/images_v007'


def main():
    frames={(r['uid'],r['frame']):r for r in json.loads((WORK/'frames.json').read_text('utf8'))}
    images=[]
    def atlas(uid,translations,style=None,overrides=None):
        edits=[]
        for frame,zh in translations.items():
            r=frames[uid,frame];rect=r['rect'];h=rect[3]-rect[1]
            e={'id':f'atlas{uid}_{frame}','ja':r['ocr'],'zh':zh,'rect':rect,'background':'transparent',
               'size':8 if h>=8 else max(4,h-1),'min_size':4,'pixel':h>=8,
               'translation_source':'reviewed_native_frame'}
            if style:e.update(style)
            if overrides and frame in overrides:e.update(overrides[frame])
            edits.append(e)
        images.append({'uid':uid,'edits':edits})
        return edits
    orange=[255,128,0,255];yellow=[255,210,0,255];cyan=[64,160,240,255]
    battle=atlas(23,{0:'过热',1:'干扰',2:'镜头污损',3:'斗志耗尽',4:'冻结',5:'眩晕',8:'装填',9:'自动操作',10:'还剩',11:'台',
                    14:'继续',16:'彻底击破',20:'终极',21:'破击',22:'机会！',23:'奥比斯',38:'观战中'},
                 {'size':10,'min_size':10,'pixel':True,'stroke':1,'shadow':0},
                 {0:{'color':orange},1:{'color':[128,160,144,255]},2:{'color':[168,152,128,255]},3:{'color':orange},
                  4:{'color':[128,176,240,255]},5:{'color':yellow},8:{'color':yellow},
                  9:{'rect':[187,18,231,27],'background':'edges','size':8,'min_size':8,'stroke':0},
                  10:{'size':8,'min_size':8,'stroke':0},11:{'size':10,'min_size':10},
                  14:{'rect':[210,29,256,47],'size':12,'min_size':12},
                  16:{'rect':[140,52,242,61],'background':'solid','background_color':[194,38,117,255],
                      'size':8,'min_size':8,'stroke':0},
                  20:{'size':24,'min_size':20,'pixel':False,'italic':True,'stroke':1,'shadow':1,'hard_edges':True},
                  21:{'size':24,'min_size':20,'pixel':False,'italic':True,'stroke':1,'shadow':1,'hard_edges':True},
                  22:{'size':22,'min_size':18,'pixel':False,'italic':True,'stroke':1,'shadow':1,'hard_edges':True},
                  23:{'size':4,'min_size':4,'pixel':False,'stroke':0},
                  38:{'rect':[178,212,256,236],'size':12,'min_size':12,'background':'solid','background_color':[30,22,47,255]}})
    battle += [{'id':'atlas23_6_ruby','ja':'かいひ','zh':'','rect':[0,32,25,39],'background':'transparent'},
               {'id':'atlas23_7_ruby','ja':'うけみ','zh':'','rect':[28,32,53,39],'background':'transparent'}]
    atlas(28,{5:'自动操作',45:'开始战斗',46:'改装',47:'退场',50:'强制出击',51:'准备',52:'距开战',73:'队伍',74:'场景',75:'规则',
              76:'取消',77:'无法挑战',89:'变更队伍',91:'更换对手',92:'不可变更',93:'可以变更',94:'计时挑战'},
          {'size':10,'min_size':10,'pixel':True,'stroke':1,'stroke_color':cyan},
          {5:{'rect':[61,3,109,12],'background':'edges','size':8,'min_size':8,'stroke':0},
           51:{'rect':[204,69,229,88],'text_rect':[204,75,228,88],'protect':[[228,69,253,88]]},
           52:{'size':8,'min_size':8,'stroke':0},
           77:{'color':[255,128,64,255],'stroke_color':[210,0,112,255]},
           92:{'stroke_color':[208,64,112,255]},
           91:{'rect':[204,110,256,130],'text_rect':[204,116,256,130]},
           89:{'rect':[97,89,256,111],'text_rect':[115,97,253,111]}})
    # The native frame of 28/91 includes its own ruby above the body; use the exact table rectangle.
    item=images[-1]
    for e in item['edits']:
        if e['id']=='atlas28_91':
            e['rect']=frames[28,91]['rect'];e.pop('text_rect',None)
        if e['id']=='atlas28_89':
            e['rect']=frames[28,89]['rect'];e.pop('text_rect',None)
    atlas(2054,{18:'核心零件效果',19:'重量',20:'价格',21:'持有数',22:'装备',23:'攻击属性',24:'技能'},
          {'size':10,'min_size':10,'pixel':True,'color':[184,184,184,255],'stroke':1},
          {18:{'size':8,'min_size':8,'stroke':0},24:{'size':8,'min_size':8,'stroke':0}})
    atlas(2060,{0:'锁定',1:'访客',2:'队长',3:'专用',15:'稀有',16:'普通',17:'超稀有',22:'战斗选择',23:'跳过'},
          {'size':8,'min_size':8,'pixel':True},
          {0:{'rect':[222,1,252,10],'background':'edges'},1:{'rect':[216,13,252,22],'background':'edges','color':yellow},
           2:{'rect':[213,25,252,34],'background':'edges','color':yellow},3:{'size':12,'min_size':12},
           15:{'color':yellow},17:{'color':[255,80,96,255]},
           22:{'size':14,'min_size':12,'pixel':False,'stroke':1,'shadow':1,'italic':True,'hard_edges':True},
           23:{'size':18,'min_size':12,'pixel':False,'stroke':1,'shadow':1,'italic':True,'hard_edges':True}})
    atlas(2049,{17:'回复？'},{'size':10,'min_size':10,'pixel':True,'color':[24,16,0,255],
                           'stroke':1,'stroke_color':[255,255,255,255]},
          {17:{'rect':[209,242,247,255],'background':'solid','background_color':[255,178,0,255]}})
    atlas(24,{25:'保养点数'},{'size':8,'min_size':8,'pixel':True})
    for uid,ja,zh in [(26,'リザルト','战斗结果'),(2062,'LBXダンジョンバトル','LBX迷宫战斗')]:
        images.append({'uid':uid,'edits':[large_label({'uid':uid,'ja':ja,'zh':zh,'translation_source':'reviewed_ui_context'})]})
    (WORK/'edit_parts').mkdir(exist_ok=True)
    (WORK/'edit_parts/atlases.json').write_text(json.dumps(images,ensure_ascii=False,indent=2),encoding='utf8')
    print('atlas images',len(images),'regions',sum(len(r['edits']) for r in images))


if __name__=='__main__':main()
