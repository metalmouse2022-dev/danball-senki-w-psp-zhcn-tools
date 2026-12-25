"""Fit the user's title artwork into the original IMAG slot on a v007 copy."""
from pathlib import Path
import hashlib
import json
import sys

import numpy as np
from PIL import Image,ImageOps
from pack_w_images_v007 import ROOT,Reader,snapshot,read_at,decode,sha,payload,need
from w_aif import Aif
from render_w_image_edits import palette_map
from w_slz_opt import compress

sys.path.insert(0,str(ROOT/'work/investigation_20261116'))
from probe_slz import decode_slz

BASE=ROOT/'build/NPJH50618_zhCN_full_v007.iso'
BASE_SHA='af797e14bf0d557ed5980d083ece347f4aaf2c7011003ac151b9450f969f617a'
TARGET=ROOT/'build/NPJH50618_zhCN_full_v008.iso'
WORK=ROOT/'work/title_manual_v008'
INPUT_SHA='3f7d6411532034943b5e54f13cfb8cd89ce49ba0d3eaab18ebce14d3cc2c2638'
SOURCE='main/1100/8'


def main():
    partial=TARGET.with_suffix('.iso.partial')
    need(not TARGET.exists() and not partial.exists(),'refusing to overwrite v008')
    source=(WORK/'input.png').read_bytes();need(sha(source)==INPUT_SHA,'user artwork snapshot changed')
    im=Image.open(WORK/'input.png').convert('RGBA');rgba=np.asarray(im)
    ys,xs=np.where(rgba[:,:,3]>1)
    need(len(xs)>0,'empty artwork')
    box=[int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)]
    small=ImageOps.contain(im.crop(box),(192,128),Image.Resampling.LANCZOS)
    offset=((192-small.width)//2,(128-small.height)//2)
    canvas=Image.new('RGBA',(192,128));canvas.paste(small,offset)
    profile=json.loads((WORK/'final_color_profile.json').read_text('utf8'))
    with BASE.open('rb') as src:
        files,_=snapshot(src,BASE.stat().st_size);reader=Reader(src,files)
        start,meta,old,e,es,container=reader.locate(SOURCE)
        base_report=json.loads(BASE.with_suffix('.json').read_text('utf8'))
        original_record=next(r for r in base_report['images'] if r['source']==SOURCE)
        need(sha(decode(old))==original_record['raw_sha256'],'v007 title does not match its build record')
        # The archived v007 build records the original v006 slot boundary and
        # the full v007 replacement digest, including its unused zero tail.
        # Validate this against v007 itself; older ISOs are not a dependency.
        op=next(r for r in base_report['operations'] if r['reasons']==[SOURCE])
        need(start==original_record['iso_offset']==op['start'] and
             meta==original_record['raw_length_field'] and e[2]==original_record['old_raw'],
             'recorded original slot layout changed')
        cap=original_record['old_packed']
        need(cap==op['length'] and op['before_sha256']==original_record['before_packed_sha256'],
             'original capacity records disagree')
        need(cap==10328,'unexpected original slot size')
        for sibling in es:
            if sibling is e or not sibling[2]:continue
            other=payload(container,sibling)
            need(sibling[3]+len(other)<=e[3] or e[3]+cap<=sibling[3], 'title slot overlaps another member')
        preimage=read_at(src,start,cap)
        need(sha(preimage)==op['after_sha256'],'full v007 title slot digest changed')
        need(preimage==old+bytes(cap-len(old)),'reserved title tail is not zero padding')
        texture=Aif(decode(old));need((texture.width,texture.height)==(256,128),'unexpected title texture size')
        quantized=canvas.quantize(colors=profile['seed_colors'],method=Image.Quantize.FASTOCTREE,
                                  dither=Image.Dither.NONE).convert('RGBA')
        used=np.unique(palette_map(np.asarray(quantized),texture.palette))
        indices=texture.indices.copy()
        indices[:,:192]=used[palette_map(np.asarray(canvas),texture.palette[used])]
        for merge in profile['merges']:
            region=indices[:,:192];region[region==merge['from']]=merge['to']
        newraw=texture.encode_indices(indices);packed=compress(newraw,old[:32])
        need(len(packed)<=cap and len(newraw)==e[2],'native image budget exceeded')
        need(packed[:8]==old[:8] and packed[12:32]==old[12:32],'SLZ flags or raw size changed')
        need(decode(packed)==newraw and decode_slz(packed)[0]==newraw,'codec roundtrip mismatch')
        need(newraw==(WORK/'final_raw.bin').read_bytes(),'reproduced artwork differs from inspected preview')
        changed=Aif(newraw);end=texture.pixel_start+texture.size
        need(newraw[:texture.pixel_start]==texture.raw[:texture.pixel_start] and
             newraw[end:]==texture.raw[end:],'native palette/metadata changed')
        need(np.array_equal(changed.indices[:,192:],texture.indices[:,192:]),'auxiliary sprite indices changed')
        patch=packed+bytes(cap-len(packed))
        src.seek(0);base_hash=hashlib.sha256()
        with partial.open('xb') as dst:
            while chunk:=src.read(4*1024*1024):
                base_hash.update(chunk);dst.write(chunk)
            need(base_hash.hexdigest()==BASE_SHA,'v007 base SHA256 changed')
            dst.seek(start);dst.write(patch)
    # Only one physical slot may differ; compare all other bytes, not just a
    # selected list of known text/font members.
    with partial.open('rb') as final,BASE.open('rb') as src:
        need(partial.stat().st_size==BASE.stat().st_size,'ISO size changed')
        updated,_=snapshot(final,partial.stat().st_size);need(updated==files,'ISO directory changed')
        pos,meta2,back,e2,_,_=Reader(final,updated).locate(SOURCE)
        need(pos==start and meta2==meta and e2==e,'MRON directory changed')
        need(back==packed and decode_slz(back)[0]==newraw,'independent final readback failed')
        need(read_at(final,start,cap)==patch,'physical slot readback failed')
        for lo,hi in [(0,start),(start+cap,BASE.stat().st_size)]:
            while lo<hi:
                size=min(4*1024*1024,hi-lo)
                need(read_at(final,lo,size)==read_at(src,lo,size),'unrelated ISO bytes changed')
                lo+=size
        final.seek(0);digest=hashlib.file_digest(final,'sha256').hexdigest()
    partial.rename(TARGET)
    report={'date':'2026-11-18','iso':str(TARGET),'size':TARGET.stat().st_size,'sha256':digest,
            'base':str(BASE),'base_sha256':BASE_SHA,'source':SOURCE,'uid':9,
            'input_snapshot':str(WORK/'input.png'),'input_sha256':INPUT_SHA,'input_dimensions':list(im.size),
            'alpha_crop_threshold':1,'alpha_bbox':box,'normalized_dimensions':list(small.size),'position':list(offset),
            'texture_dimensions':[256,128],'main_frame':[0,0,192,128],'iso_offset':start,
            'old_packed':len(old),'new_packed':len(packed),'original_slot_limit':cap,'raw_size':len(newraw),
            'raw_sha256':sha(newraw),'color_profile':profile,'slot_before_sha256':sha(preimage),
            'slot_after_sha256':sha(patch),'checks':{'two_slz_decoders':True,'final_iso_readback':True,
            'palette_metadata_and_auxiliary_slices_unchanged':True,'all_other_iso_bytes_identical':True,
            'iso_size_and_directory_unchanged':True,'within_original_resource_budget':True},
            'offline_verified':True,'runtime_verified':False,
            'scope':'Only main/1100/8 title logo; other images, corner signature, text, fonts and executable retain v007 bytes.'}
    TARGET.with_suffix('.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    changed.image().save(WORK/'final_native.png')
    print(json.dumps({k:v for k,v in report.items() if k not in ('color_profile','checks')},ensure_ascii=False))


if __name__=='__main__':main()
