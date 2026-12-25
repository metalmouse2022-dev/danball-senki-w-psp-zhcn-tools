"""Prepare reviewed native-frame edits plus catalog-backed title cards."""
from pathlib import Path
import json
import re
import unicodedata
import cv2
import numpy as np
from PIL import Image
from w_font import ROOT,need

WORK=ROOT/'work/images_v007'


def large_label(row):
    uid=row['uid'];rgba=np.array(Image.open(WORK/'png'/f'{uid:04d}.png').convert('RGBA'))
    ink=(rgba[:,:,3]>64)&(rgba[:,:,:3].min(2)>200)
    ys=np.where(ink.sum(1)>0)[0]
    runs=np.split(ys,np.where(np.diff(ys)>1)[0]+1)
    body=max(runs,key=len);by0,by1=int(body[0]),int(body[-1])+1
    ys,xs=np.where(rgba[:,:,3]>0);rect=[int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1]
    text_rect=[rect[0],max(rect[1],by0-1),rect[2],rect[3]]
    ja=unicodedata.normalize('NFKC',row['ja']);zh=unicodedata.normalize('NFKC',row['zh'])
    prefix=re.match(r'[A-Za-z0-9ΩΣ∞]+',ja);suffix=re.search(r'[A-Za-z0-9]+$',ja)
    protect=[]
    if prefix or suffix:
        count,cc,stats,_=cv2.connectedComponentsWithStats(ink[by0:by1].astype(np.uint8),8)
        components=sorted([(i,s.tolist()) for i,s in enumerate(stats[1:],1) if s[3]>=(by1-by0)*.55 and s[4]>10],key=lambda s:s[1][0])
        token=prefix[0] if prefix else suffix[0];n=len(token)
        chosen=components[:n] if prefix else components[-n:]
        need(len(chosen)==n,f'cannot isolate non-Japanese prefix {uid}')
        px0=max(0,min(s[0] for _,s in chosen)-2)
        px1=min(rgba.shape[1],max(s[0]+s[2] for _,s in chosen)+3)
        english=np.zeros(ink.shape,bool)
        english[by0:by1]=np.isin(cc,[i for i,_ in chosen])
        japanese=ink&~english
        de=cv2.distanceTransform((~english).astype(np.uint8),cv2.DIST_L2,5)
        dj=cv2.distanceTransform((~japanese).astype(np.uint8),cv2.DIST_L2,5)
        protect_mask=(rgba[:,:,3]>0)&(de<=3)&(de<=dj)
        mask_path=WORK/'protect'/f'{uid:04d}.png';mask_path.parent.mkdir(exist_ok=True)
        Image.fromarray((protect_mask*255).astype(np.uint8)).save(mask_path)
        if prefix:
            need(zh.startswith(token),f'English prefix changed in translation {uid}: {zh}')
            zh=zh[len(token):];text_rect[0]=px1
        else:
            need(zh.endswith(token),f'English suffix changed in translation {uid}: {zh}')
            zh=zh[:-len(token)];text_rect[2]=px0
    result={'id':f'label_{uid}','ja':ja,'zh':zh,'rect':rect,'text_rect':text_rect,
            'background':'transparent','size':by1-by0,'min_size':max(8,by1-by0-6),
            'italic':True,'stroke':1,'shadow':1,'hard_edges':True,'protect':protect,
            'translation_source':row['translation_source']}
    if prefix or suffix:
        result['protect_mask']=str(mask_path.relative_to(WORK))
        result['align']='left' if prefix else 'right'
    return result


def main():
    images=[]
    labels=json.loads((WORK/'label_drafts.json').read_text('utf8'))
    for row in labels:images.append({'uid':row['uid'],'edits':[large_label(row)]})
    frames={(r['uid'],r['frame']):r for r in json.loads((WORK/'frames.json').read_text('utf8'))}
    chinese={0:'选择',1:'确认',2:'取消',3:'帮助',4:'变更战术',5:'完成',6:'切换操作角色',7:'继续',8:'变更自动操作',9:'详细数据',
             12:'战术',22:'确认并完成',23:'排序',24:'翻页',26:'详细／简略',27:'字退格',28:'取消',30:'平假',31:'片假',35:'切换',
             36:'帮助',37:'锁定',38:'重量',39:'属性',41:'调校点数',42:'装甲',43:'弹数',44:'重量',45:'默认配色',46:'专用',47:'大师',48:'自动补充',
             49:'自动操作',50:'威力',51:'速度',52:'等级',58:'改装错误',69:'核心槽大小',73:'战术',84:'房间',85:'距开战还有',88:'房主',
             96:'场景',97:'状态',98:'出售',99:'旋转',100:'帮助',101:'商品列表',102:'切换数据',103:'取下',104:'改装',
             105:'更换队伍',106:'改装',107:'切换显示',108:'更换角色',109:'变更模式',110:'取消标记',112:'改装中',113:'队伍编成中',
             114:'技能',115:'切换类别',116:'变更',117:'更换零件',118:'变更角色',119:'移动',120:'查看',121:'删除',122:'更新',123:'使用道具'}
    edits=[]
    for frame,zh in chinese.items():
        r=frames[2,frame];rect=r['rect'];h=rect[3]-rect[1]
        size=8 if h>=8 else min(6,h)
        e={'id':f'atlas2_{frame}','ja':r['ocr'],'zh':zh,'rect':rect,'background':'transparent','size':size,'min_size':size if size==8 else 4,
           'pixel':size in (8,10,12),'translation_source':'reviewed_native_frame'}
        if frame in (30,31):e.update(size=12,min_size=12,pixel=True)
        if frame in (43,44,46):e.update(size=10,min_size=10,pixel=True)
        if frame==27:
            e.update(text_rect=[190,143,226,156],size=10,min_size=10,pixel=True,protect=[[184,141,190,156]])
        if frame==28:e.update(size=12,min_size=12,pixel=True)
        inner={47:[207,242,252,254],48:[196,230,252,238],49:[202,222,253,228],58:[199,209,249,218],
               88:[134,76,156,85],112:[48,242,109,255],113:[118,242,187,255]}
        if frame in inner:e.update(rect=inner[frame],background='edges')
        edits.append(e)
    images.append({'uid':2,'edits':edits})
    images.append({'uid':3,'edits':[{'id':'credit','ja':'','zh':'metalmouse汉化','rect':[8,8,105,24],
                                   'text_rect':[9,9,104,23],'background':'preserve','size':12,'min_size':12,
                                   'pixel':True,'shadow':1,'align':'left','translation_source':'user_exact_signature'}]})
    for extra in sorted((WORK/'edit_parts').glob('*.json')):
        for item in json.loads(extra.read_text('utf8')):
            existing=next((x for x in images if x['uid']==item['uid']),None)
            if existing:existing['edits'].extend(item['edits'])
            else:images.append(item)
    (WORK/'edits.json').write_text(json.dumps({'base':'v006','images':images,'status':'in_progress'},ensure_ascii=False,indent=2),encoding='utf8')
    print('prepared',len(images),'images',sum(len(i['edits']) for i in images),'regions')


if __name__=='__main__':main()
