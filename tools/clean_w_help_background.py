"""Recover the common help background from text/diagram-masked originals."""
from pathlib import Path
import json
import warnings
import cv2
import numpy as np
from PIL import Image
from w_font import ROOT

WORK=ROOT/'work/images_v007'
FIGURES={2660:[[45,110,322,195]],2664:[[162,81,323,224]],2666:[[138,88,264,240]],
         2668:[[140,42,315,155]],2670:[[227,76,443,220]],2672:[[16,42,156,85],[120,88,164,210]],
         2676:[[19,47,260,92],[20,142,211,214],[250,145,453,214]],2678:[[126,129,350,233]],
         2680:[[299,73,453,163],[175,182,216,274]],2682:[],2686:[],2688:[],
         2690:[[139,63,221,110],[393,40,444,95],[101,122,164,171],[396,117,446,168],[127,216,187,258],[387,190,442,233]],
         2662:[],2674:[]}
ROW_FIELDS={2660:{2,4,9,10},2662:{0,3,6,8,10},2664:{0,2,8,9},
            2666:{1,3,5,7,11,13,14,15,16,17},2668:{0,1,2,3,4,9},
            2670:{0,3,4,5,6,7,8,9},2672:{7,11},2674:{0,2,4},
            2676:{0,3,4},2678:{1,2,3,4,5},2680:{0,2,4,6,10,11,12,13},
            2682:{0,2,4},2686:set(),2688:set(),2690:{0,2,4,6,8,10}}


def main():
    values=[]
    for uid in range(2604,2698,2):
        if uid==2614:continue
        a=np.asarray(Image.open(WORK/'png'/f'{uid:04d}.png').convert('RGBA'))
        b=np.asarray(Image.open(WORK/'png'/f'{uid+1:04d}.png').convert('RGBA'))
        rgb=np.concatenate([a,b],axis=0)[:,:,:3]
        gray=((rgb.max(2)-rgb.min(2)<50)&(rgb.max(2)>75)).astype(np.uint8)
        mask=cv2.dilate(gray,np.ones((7,7),np.uint8)).astype(bool)
        if uid in FIGURES:
            mask[:38]=True
            rectangles=FIGURES[uid]
        else:rectangles=[[116,19,391,190]]
        for x0,y0,x1,y1 in rectangles:mask[y0:y1,x0:x1]=True
        value=rgb.astype(np.float32);value[mask]=np.nan;values.append(value)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',RuntimeWarning)
        bg=np.nanmedian(np.stack(values),axis=0)
    missing=np.isnan(bg).any(2)
    bg=np.nan_to_num(bg).astype(np.uint8)
    bg=cv2.inpaint(bg,missing.astype(np.uint8),5,cv2.INPAINT_TELEA)
    rgba=np.concatenate([bg,np.full((*bg.shape[:2],1),255,np.uint8)],axis=2)
    (WORK/'templates').mkdir(exist_ok=True)
    Image.fromarray(rgba).save(WORK/'templates/help_blue_clean.png')
    path=WORK/'composite_edits.json';groups=json.loads(path.read_text('utf8'))
    for g in groups:
        uid=g['uids'][0]
        a=np.asarray(Image.open(WORK/'png'/f'{uid:04d}.png').convert('RGBA'))
        b=np.asarray(Image.open(WORK/'png'/f'{uid+1:04d}.png').convert('RGBA'))
        src=np.concatenate([a,b],axis=0)
        for e in g['edits']:
            x0,y0,x1,y1=e['rect'];part=src[y0:y1,x0:x1,:3]
            ref=bg[y0:y1,x0:x1]
            colored=(part[:,:,2].astype(int)-part[:,:,0].astype(int))>18
            diff=float(np.abs(part.astype(int)-ref.astype(int))[colored].mean()) if colored.any() else 99
            field=e['id'].rsplit('_',1)[-1]
            is_row=e['id'].endswith('_title') or (field.isdigit() and int(field) in ROW_FIELDS[uid])
            e['background']='clean_row' if is_row else 'clean_template'
            e['template']='templates/help_blue_clean.png'
            e['erase_radius']=3
            if e.get('size')==10:
                e['size']=12;e['min_size']=12
        # Keep the mixed English fragments in their exact original coordinates.
        by={e['id']:e for e in g['edits']}
        if uid==2668:
            by['help2668_11']['rect']=[145,254,174,272]
            by['help2668_11'].update(size=12,min_size=12)
            by['help2668_12']['rect']=[198,254,359,272]
        if uid==2672:
            by['help2672_8']['rect']=[145,234,221,254];by['help2672_8']['zh']='指定武器、'
            by['help2672_9']['rect']=[252,234,399,254];by['help2672_9']['zh']='零件装备时，'
            by['help2672_11'].update(ink='cyan',color=[64,224,255,255])
        if uid==2660:
            by['help2660_10'].update(ink='bright',color=[255,245,170,255])
        if uid==2664:
            by['help2664_4']['zh']='档速度最快，'
        if uid==2688:
            by['help2688_0']['zh']='花费资金，可获得零件或核心零件。'
        if uid==2674:
            by['help2674_1']['rect']=[103,74,330,98];by['help2674_1']['zh']='不足及异常状态的恢复道具。'
            g['edits'].append({'id':'help2674_quote','zh':'','rect':[74,80,80,97],
                              'background':'clean_template','template':'templates/help_blue_clean.png','erase_radius':2})
        if uid==2690:
            e=by['help2690_11'];e['rect']=[293,209,349,232];e['zh']='敌我';e['align']='right'
            g['edits'].append(dict(e,id='help2690_lbx_suffix',rect=[383,209,451,232],zh='棋子。',align='left'))
        anchors={
            2660:[([167,69,207,84],3,None,0),([33,81,74,95],3,None,1),([336,101,378,115],3,None,3),([36,233,77,248],3,None,6)],
            2662:[([47,59,87,74],3,None,0),([59,80,100,95],3,None,1),([49,128,90,143],3,None,3),
                  ([60,149,101,164],3,None,4),([293,149,331,165],3,None,11)],
            2664:[([341,196,362,211],1,None,4),([83,257,122,273],3,None,6),([207,256,246,272],3,None,7)],
            2668:[([145,232,176,248],2,None,10),([174,256,203,273],2,11,12)],
            2672:[([220,239,260,255],3,8,9)],
            2674:[([80,81,108,97],2,None,1)],
            2690:[([343,216,384,232],3,11,'lbx_suffix')],
        }
        for window,n,left_id,right_id in anchors.get(uid,[]):
            ax,ay,bx,byy=window;crop=src[ay:byy,ax:bx,:3]
            seed=((crop.max(2)-crop.min(2)<70)&(crop.min(2)>100)).astype(np.uint8)
            _,labels,stats,_=cv2.connectedComponentsWithStats(seed,8)
            candidates=sorted([s for s in stats[1:] if s[3]>=(byy-ay)*.35 and s[4]>4],key=lambda s:s[0])
            chosen=candidates[:n]
            if len(chosen)!=n:raise ValueError(f'English anchor detection failed {uid} {window}')
            left=max(ax,ax+min(int(s[0]) for s in chosen)-1)
            right=min(bx,ax+max(int(s[0]+s[2]) for s in chosen)+1)
            protection=[left,ay,right,byy]
            baseline=ay+max(int(s[1]+s[3]) for s in chosen)
            def align_baseline(e):
                top=baseline-e['size']-2
                e['rect'][1]=min(e['rect'][1],top)
                e['text_rect']=[e['rect'][0],top,e['rect'][2],baseline]
                e['valign']='bottom'
            if left_id is not None:
                e=by[f'help{uid}_{left_id}'];e['rect'][2]=left;e.setdefault('protect',[]).append(protection)
                align_baseline(e)
            if right_id is not None:
                key=f'help{uid}_{right_id}'
                e=next(q for q in g['edits'] if q['id']==key)
                e['rect'][0]=right;e.setdefault('protect',[]).append(protection)
                align_baseline(e)
    # A narrow column requires a different line break at the unchanged 12px size.
    for g in groups:
        for e in g['edits']:
            if e['id']=='help2666_0':e['zh']='选对武器型号，\n可提升攻击力。'
    path.write_text(json.dumps(groups,ensure_ascii=False,indent=2),encoding='utf8')
    print('clean background sources',len(values),'missing pixels reconstructed',int(missing.sum()))


if __name__=='__main__':main()
