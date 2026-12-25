"""Independent byte-identical ins CPK relocation and old-slot diagnostic images.

Only reads the accepted v002. Never modifies executable, CPK internals or fonts.
"""
import hashlib,json,struct,sys
from pathlib import Path
import pycdlib
from w_iso9660 import snapshot,owners,need,read_at,SECTOR
from investigate_w_relocation import ROOT,INV,WORK,SOURCE,SOURCE_SHA,INSTALL,PACKAGE,regionhash
sys.path.insert(0,str(INV))
from probe_resources import Archive
import slz

DEST=ROOT/'experiments/font_relocation_r01'
CHUNK=4*1024*1024

def patched_chunk(old,position,patches,payload):
    result=bytearray(old)
    for p in patches:
        a=max(position,p['start']);b=min(position+len(old),p['end'])
        if a>=b:continue
        if p['kind']=='copy':
            replacement=read_at(payload,p['source_start']+a-p['start'],b-a)
        elif p['kind']=='zero':replacement=bytes(b-a)
        else:replacement=p['data'][a-p['start']:b-p['start']]
        result[a-position:b-position]=replacement
    return result

def build(diagnostic,investigation):
    suffix='_old49080_zero' if diagnostic else ''
    target=DEST/f'NPJH50618_v002_reloc_ins_r01{suffix}.iso';partial=target.with_suffix('.iso.partial');audit=target.with_suffix('.json')
    need(not any(p.exists() for p in (target,partial,audit)),'refusing to overwrite a test artifact')
    with SOURCE.open('rb') as src:
        before,occupied=snapshot(src,SOURCE.stat().st_size);ins=before[INSTALL];cpk=before[PACKAGE]
        need(owners(occupied,ins.allocation)==[INSTALL] and owners(occupied,cpk.allocation)==[PACKAGE],'shared source/destination sectors')
        need(cpk.size<=ins.size and cpk.size%SECTOR==0,'CPK no longer fits')
        dir_start=ins.offset//SECTOR*SECTOR;listing=read_at(src,dir_start,SECTOR);pos=ins.offset-dir_start;n=len(ins.data)
        need(listing[pos:pos+n]==ins.data,'installation directory record differs')
        updated=listing[:pos]+listing[pos+n:]+bytes(n)
        extent=struct.pack('<I',ins.lba)+struct.pack('>I',ins.lba)
        patches=[{'start':dir_start,'end':dir_start+SECTOR,'kind':'literal','data':updated},
                 {'start':cpk.offset+2,'end':cpk.offset+10,'kind':'literal','data':extent},
                 {'start':ins.lba*SECTOR,'end':ins.lba*SECTOR+cpk.size,'kind':'copy','source_start':cpk.lba*SECTOR}]
        original=Archive(src,{'path':PACKAGE,'lba':cpk.lba,'size':cpk.size})
        old_member=original.extract('49080');m=original.members['49080'];old_member_start=original.base+m['offset']
        if diagnostic:
            interval=(old_member_start,old_member_start+m['stored_size'])
            need(owners(occupied,interval)==[PACKAGE],'diagnostic bytes not exclusively owned by old CPK')
            need([k for k,x in original.members.items() if original.base+x['offset']<interval[1] and interval[0]<original.base+x['offset']+x['stored_size']]==['49080'],'diagnostic member not exclusive')
            patches.append({'start':interval[0],'end':interval[1],'kind':'zero'})
    patches.sort(key=lambda p:p['start'])
    for a,b in zip(patches,patches[1:]):need(a['end']<=b['start'],'patch regions overlap')
    basehash=hashlib.sha256();writtenhash=hashlib.sha256();position=0
    with SOURCE.open('rb') as src,SOURCE.open('rb') as payload,partial.open('xb') as dst:
        while old:=src.read(CHUNK):
            basehash.update(old);new=patched_chunk(old,position,patches,payload);dst.write(new);writtenhash.update(new);position+=len(old)
    need(basehash.hexdigest()==SOURCE_SHA,'accepted baseline changed')
    need(position==investigation['iso_bytes'],'output size changed')
    # Full independent readback proves all bytes outside the explicit patch ranges unchanged.
    finalhash=hashlib.sha256();position=0
    with SOURCE.open('rb') as src,SOURCE.open('rb') as payload,partial.open('rb') as dst:
        while old:=src.read(CHUNK):
            new=dst.read(len(old));need(new==patched_chunk(old,position,patches,payload),'unexpected ISO difference')
            finalhash.update(new);position+=len(old)
        need(not dst.read(1),'trailing bytes')
    need(finalhash.digest()==writtenhash.digest(),'ISO write/read hash mismatch')
    with partial.open('rb') as f:
        after,used=snapshot(f,position)
        need(after.keys()==before.keys()-{INSTALL},'unexpected directory entries')
        for name,r in after.items():
            expected=before[name].data
            if name==PACKAGE:expected=expected[:2]+extent+expected[10:]
            need(r.data==expected,f'unrelated directory metadata changed: {name}')
        need(after[PACKAGE].lba==ins.lba and after[PACKAGE].size==cpk.size,'CPK record not relocated')
        need(owners(used,ins.allocation)==[PACKAGE] and not owners(used,cpk.allocation),'unexpected relocated ownership')
        expected_hash=next(x['sha256'] for x in investigation['cpks'] if x['path']==PACKAGE)
        need(regionhash(f,ins.lba*SECTOR,cpk.size)==expected_hash,'relocated CPK content changed')
        moved=Archive(f,{'path':PACKAGE,'lba':ins.lba,'size':cpk.size})
        need(moved.info==original.info and moved.members==original.members and moved.packets==original.packets,'CPK indexes changed')
        member=moved.extract('49080');need(member==old_member,'selected MRON content changed')
        for r in investigation['selected_font_resources']:
            raw=slz.decompress(member,r['member_offset'])
            need(len(raw)==r['raw_bytes'] and hashlib.sha256(raw).hexdigest()==r['raw_sha256'],'selected font data changed')
        if diagnostic:need(not any(read_at(f,old_member_start,m['stored_size'])),'old diagnostic member not cleared')
        else:need(read_at(f,old_member_start,m['stored_size'])==old_member,'old member changed in normal relocation')
    independent=pycdlib.PyCdlib();independent.open(str(partial))
    try:
        rec=independent.get_record(iso_path=PACKAGE)
        need(rec.extent_location()==ins.lba and rec.data_length==cpk.size,'independent ISO reader disagrees')
        need(b'INSDATA.DNS' not in {x.file_identifier() for x in independent.list_children(iso_path='/PSP_GAME/INSDIR')},'installation file still listed')
    finally:independent.close()
    partial.rename(target)
    report={'iso':str(target),'sha256':finalhash.hexdigest(),'bytes':position,'source':str(SOURCE),'source_sha256':SOURCE_SHA,
            'mode':'relocation plus exclusive old member 49080 zero diagnostic' if diagnostic else 'relocation only; old bytes preserved',
            'removed_directory_record':INSTALL,'preserved_package_path':PACKAGE,'old_package_lba':cpk.lba,'new_package_lba':ins.lba,
            'package_bytes':cpk.size,'package_sha256':expected_hash,'cpk_index_members_checked':len(moved.members),
            'cpk_mron_rmd_rmdt_byte_identical':True,'executable_unchanged':True,'font_parameters_unchanged':True,
            'unrelated_files_unchanged':True,'two_iso_readers_agree':True,'new_extent_exclusive':True,
            'full_iso_diff_confined_to_recorded_ranges':True,'patch_ranges':[{k:v for k,v in p.items() if k!='data'} for p in patches],
            'selected_font_resources':investigation['selected_font_resources'],'offline_verified':True,'runtime_passed':False}
    audit.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:report[k] for k in ('iso','sha256','mode','old_package_lba','new_package_lba','offline_verified','runtime_passed')},ensure_ascii=False),flush=True)

def main():
    investigation=json.loads((WORK/'investigation.json').read_text(encoding='utf8'))
    need(investigation['static_ready'] and investigation['source_sha256']==SOURCE_SHA,'investigation not ready')
    DEST.mkdir(parents=True,exist_ok=True)
    build(False,investigation);build(True,investigation)

if __name__=='__main__':main()
