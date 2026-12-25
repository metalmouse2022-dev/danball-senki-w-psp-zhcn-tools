"""Localize PSP menu/save PNGs, reusing original English bitmap words."""
from pathlib import Path
import json
import hashlib
from collections import Counter
import numpy as np
from PIL import Image
from render_w_image_edits import word
from w_font import ROOT,need

WORK=ROOT/'work/images_v007'


def main():
    inventory=json.loads((WORK/'system/inventory.json').read_text('utf8'))
    source=Image.open(WORK/'system/PSP_GAME_PIC0.PNG').convert('RGBA')
    original=np.asarray(source)
    background=Counter(map(tuple,original[32:163,18:300].reshape(-1,4))).most_common(1)[0][0]
    canvas=source.copy()
    canvas.paste(tuple(int(x) for x in background),(18,32,300,163))
    boxes={'LBXq':[153,39,202,57],'LBX':[160,39,194,57],'RPG':[254,60,296,78]}
    tiles={k:source.crop(v) for k,v in boxes.items()}
    lines=[
        [('zh','描绘少年们操控小型玩具机器人'),('en','LBXq')],
        [('zh','展开战斗的模型拼装'),('en','RPG')],
        [('zh','新威胁“探测者”的出现，')],
        [('zh','让全球的'),('en','LBX'),('zh','突然陷入暴走。')],
        [('zh','事关地球存亡，山野班、大空弘、')],
        [('zh','花咲兰等人的战斗，现在开始！')],
    ]
    english=[]
    for n,line in enumerate(lines):
        x=20;top=34+n*21
        for kind,value in line:
            tile=tiles[value] if kind=='en' else word(value,12,pixel=True,shadow=1)
            need(x+tile.width<=298,'system introduction line too long')
            y=top+(21-tile.height)//2
            if kind=='en':
                canvas.paste(tile,(x,y))
                english.append({'word':value,'source_box':boxes[value],'dest_box':[x,y,x+tile.width,y+tile.height]})
            else:canvas.alpha_composite(tile,(x,y))
            x+=tile.width+1
    out=np.asarray(canvas);mask=np.zeros(out.shape[:2],bool);mask[32:163,18:300]=True
    need(np.array_equal(out[~mask],original[~mask]),'system image outside pixels changed')
    for e in english:
        a,b,c,d=e['dest_box']
        need(np.array_equal(out[b:d,a:c],np.asarray(tiles[e['word']])),'English word pixels changed')
    dest=WORK/'system/edited_PSP_GAME_PIC0.PNG';canvas.save(dest,optimize=True,compress_level=9)
    patches=[]
    for row in inventory:
        if row['matching_uids']:
            uid=row['matching_uids'][0]
            encoded=(WORK/'edited_raw'/f'{uid:04d}.bin').read_bytes()
            target=WORK/'system'/('edited_'+row['path'].strip('/').replace('/','_'))
            target.write_bytes(encoded)
        elif row['path']=='/PSP_GAME/PIC0.PNG':target=dest;encoded=dest.read_bytes()
        else:continue
        need(len(encoded)<=row['size'],'system PNG exceeds original size')
        with Image.open(target) as im:need(list(im.size)==row['dimensions'],'system PNG dimensions changed')
        patches.append({**row,'new_file':str(target),'new_size':len(encoded),
                        'new_sha256':hashlib.sha256(encoded).hexdigest()})
    report={'patches':patches,'introduction_english_copies':english,
            'introduction_scope':'Reflowed Chinese within the original text panel; original English bitmap words copied 1:1.',
            'unchanged_system_background':'/PSP_GAME/PIC1.PNG','offline_verified':True}
    (WORK/'system/patches.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print('system PNGs',len(patches),'intro bytes',len(dest.read_bytes()))


if __name__=='__main__':main()
