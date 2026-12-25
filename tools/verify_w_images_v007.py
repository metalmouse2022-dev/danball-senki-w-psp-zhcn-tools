"""Read back image changes, validate native metadata/ROIs, sample a second codec."""
import io
import json
import sys
from collections import defaultdict

import numpy as np
from PIL import Image
from pack_w_images_v007 import ROOT, WORK, TARGET, Reader, snapshot, read_at, decode, sha, need
from w_aif import Aif

sys.path.insert(0,str(ROOT/'work/investigation_20261116'))
from probe_slz import decode_slz


def masks(shape, edits):
    allowed=np.zeros(shape,bool);protected=np.zeros(shape,bool)
    for e in edits:
        x0,y0,x1,y1=e['rect'];allowed[y0:y1,x0:x1]=True
        for a,b,c,d in e.get('protect',[]):protected[b:d,a:c]=True
        if e.get('protect_mask'):
            protected|=np.asarray(Image.open(WORK/e['protect_mask']).convert('L'))>0
    return allowed,protected


def pixels(raw):
    return np.asarray(Image.open(io.BytesIO(raw)).convert('RGBA')) if raw.startswith(b'\x89PNG') else Aif(raw).rgba


def main():
    build=json.loads(TARGET.with_suffix('.json').read_text('utf8'))
    edits={r['uid']:r['edits'] for r in json.loads((WORK/'edits.json').read_text('utf8'))['images']}
    composite={}
    for group in json.loads((WORK/'composite_edits.json').read_text('utf8')):
        shapes=[pixels((WORK/'raw'/f'{uid:04d}.bin').read_bytes()).shape[:2] for uid in group['uids']]
        allowed,protected=masks((sum(s[0] for s in shapes),shapes[0][1]),group['edits'])
        offset=0
        for uid,shape in zip(group['uids'],shapes):
            composite[uid]=allowed[offset:offset+shape[0]],protected[offset:offset+shape[0]]
            offset+=shape[0]
    selected=[2,3,9,16,23,28,2054,2062,2118,2208,2620,2634,2662,2672,2690,2722]
    checked=[];samples=[];seen=set();system=[]
    with TARGET.open('rb') as f:
        files,_=snapshot(f,TARGET.stat().st_size);reader=Reader(f,files)
        for row in build['images']:
            uid=row['uid']
            if uid in seen:continue
            seen.add(uid)
            _,_,packed,e,_,_=reader.locate(row['source']);raw=decode(packed)
            need(sha(raw)==row['raw_sha256'],'final raw differs from rendered input')
            old=(WORK/'raw'/f'{uid:04d}.bin').read_bytes()
            if raw.startswith(b' FIA'):
                tex=Aif(raw);start=tex.pixel_start;end=start+tex.size
                need(raw[:start]==old[:start] and raw[end:]==old[end:],'native metadata or palette changed')
            before=pixels(old);after=pixels(raw)
            need(before.shape==after.shape,'texture dimensions changed')
            allowed,protected=composite[uid] if uid in composite else masks(before.shape[:2],edits[uid])
            need(np.array_equal(before[~allowed],after[~allowed]),'final pixels outside Japanese ROI changed')
            need(np.array_equal(before[protected],after[protected]),'final protected English pixels changed')
            checked.append({'uid':uid,'source':row['source'],'native_metadata_unchanged':True,
                            'outside_roi_unchanged':True,'explicit_protection_pixels':int(protected.sum())})
            if uid in selected:
                other,info=decode_slz(packed)
                need(other==raw,'independent SLZ decoder disagrees')
                samples.append({'uid':uid,'source':row['source'],'codec':info['method'],'passed':True})
        for row in build['system_images']:
            rec=files[row['path']];raw=read_at(f,rec.lba*2048,rec.size)
            with Image.open(io.BytesIO(raw)) as im:
                im.load();need(list(im.size)==row['dimensions'],'system PNG dimensions changed')
            system.append({'path':row['path'],'size':rec.size,'passed':True})
            if row['path']=='/PSP_GAME/PIC0.PNG':
                old=pixels((WORK/'system/PSP_GAME_PIC0.PNG').read_bytes());new=pixels(raw)
                report=json.loads((WORK/'system/patches.json').read_text('utf8'))
                for word in report['introduction_english_copies']:
                    a,b,c,d=word['source_box'];x,y,z,w=word['dest_box']
                    need(np.array_equal(old[b:d,a:c],new[y:w,x:z]),'system English copy changed')
    need(len(samples)==16 and len(checked)==build['changed_image_resources'],'verification coverage missing')
    # Image buffer UUIDs must not alias a different, unedited payload.
    groups=defaultdict(list);inventory=json.loads((WORK/'inventory.json').read_text('utf8'))
    for r in inventory['unique']:
        with (WORK/'raw'/f"{r['uid']:04d}.bin").open('rb') as f:header=f.read(96)
        if header.startswith(b' FIA'):groups[header[0x50:0x60].hex()].append(r['uid'])
    conflicts=[{'uuid':key,'uids':uids} for key,uids in groups.items() if len(uids)>1 and seen.intersection(uids)]
    need(not conflicts,'edited texture shares a buffer UUID with a different raw image')
    result={'iso':str(TARGET),'sha256':build['sha256'],'images_checked':len(checked),'expected':277,
            'images':checked,'independent_slz_samples':samples,'system_pngs':system,
            'uuid_inventory_scanned':len(inventory['unique']),'shared_uuid_conflicts':conflicts,
            'failed':0,'offline_verified':True,'runtime_verified':False,
            'visual_review_uids':selected,'visual_review_note':'Native previews inspected; not game screen captures.'}
    (WORK/'final_readback.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('images','independent_slz_samples','system_pngs')},ensure_ascii=False))


if __name__=='__main__':main()
