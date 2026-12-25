"""Reviewed startup notices, DLC captions and story time cards."""
from pathlib import Path
import json
import numpy as np
from PIL import Image
from w_font import ROOT

WORK=ROOT/'work/images_v007'


def main():
    images=[]
    def lines(uid,rows,boxes,pixel=12):
        rgba=np.asarray(Image.open(WORK/'png'/f'{uid:04d}.png').convert('RGBA'))
        mask=(rgba[:,:,:3].max(2)>60)&(rgba[:,:,3]>0)
        if uid in (6,2063):mask[:60]=False
        yy,xx=np.where(mask)
        erase=[max(0,int(xx.min())-1),max(0,int(yy.min())-1),min(rgba.shape[1],int(xx.max())+2),min(rgba.shape[0],int(yy.max())+2)]
        edits=[{'id':f'card{uid}_erase','ja':'Japanese paragraph and ruby','zh':'','rect':erase,'background':'black'}]
        for n,(zh,rect) in enumerate(zip(rows,boxes)):
            edits.append({'id':f'card{uid}_{n}','ja':'visually_reviewed_notice_line','zh':zh,'rect':rect,
                          'background':'black','size':pixel,'min_size':pixel,'pixel':True,
                          'translation_source':'reviewed_image_text'})
        images.append({'uid':uid,'edits':edits})
    lines(5,['〈注意〉','未经权利人许可，','通过互联网发布、传播游戏软件，','或明知属于非法网络发布，',
             '仍然下载的行为，','均受到法律的严格禁止。','敬请理解并予以配合。'],
          [[190,31,290,57],[115,61,365,90],[75,91,405,120],[75,121,405,150],
           [150,151,330,180],[120,181,360,210],[65,211,415,240]])
    notice=['使用数据修改工具等','改写游戏存档后，','游戏可能无法正常运行。','检测到非法数据时，该存档',
            '可能无法用于对战等功能。','强烈建议不要使用','存档修改软件。']
    boxes=[[130,61,350,90],[135,91,345,116],[65,116,415,142],[75,143,405,169],
           [105,169,375,196],[75,196,405,224],[155,225,325,252]]
    for uid in (6,2063):lines(uid,notice,boxes)
    # Preserve all Latin equipment identifiers and the PlayStation Store wordmark.
    for uid in (10,11):
        edits=[]
        for n,(ja,zh,rect,alignment) in enumerate([
            ('オーディーン','奥丁',[18,5,80,24],'right'),('と','与',[108,5,118,24],'left'),
            ('アキレス','阿喀琉斯',[118,5,157,24],'right'),('を手に入れろ','等你来获取',[172,5,232,24],'left')]):
            edits.append({'id':f'dlc{uid}_{n}','ja':ja,'zh':zh,'rect':rect,'background':'transparent',
                          'size':10,'min_size':10,'pixel':True,'align':alignment,
                          'translation_source':'reviewed_image_text'})
        edits.append({'id':f'dlc{uid}_bottom','ja':'additional story promotion',
                      'zh':'限时免费配信追加剧情「米泽尔篇」！' if uid==10 else '推出「米泽尔篇」！',
                      'rect':[15,27,249,48] if uid==10 else [114,27,224,48],
                      'background':'transparent','size':10,'min_size':10,'pixel':True,
                      'align':'center' if uid==10 else 'left','translation_source':'reviewed_image_text'})
        images.append({'uid':uid,'edits':edits})
    for uid,ja,zh in [(2593,'次の日','第二天'),(2595,'数時間後','数小时后'),(2597,'数時間前','数小时前'),
                      (2598,'同時刻 オメガダイン','同时　欧米伽戴因')]:
        rgba=np.asarray(Image.open(WORK/'png'/f'{uid:04d}.png').convert('RGBA'))
        mask=(rgba[:,:,:3].max(2)>90)&(rgba[:,:,3]>0);ys,xs=np.where(mask)
        rect=[max(0,int(xs.min())-2),max(0,int(ys.min())-2),min(512,int(xs.max())+3),min(256,int(ys.max())+3)]
        images.append({'uid':uid,'edits':[{'id':f'time_{uid}','ja':ja,'zh':zh,'rect':rect,'background':'black',
                       'size':27,'min_size':20,'italic':True,'stroke':1,'shadow':0,'hard_edges':True,
                       'translation_source':'reviewed_image_text'}]})
    lines(2602,['本作品纯属虚构。','与现实中的人物、团体、','事件等均无任何关系。'],
          [[100,82,388,113],[95,114,390,145],[115,146,365,178]],12)
    (WORK/'edit_parts/cards.json').write_text(json.dumps(images,ensure_ascii=False,indent=2),encoding='utf8')
    print('card images',len(images))


if __name__=='__main__':main()
