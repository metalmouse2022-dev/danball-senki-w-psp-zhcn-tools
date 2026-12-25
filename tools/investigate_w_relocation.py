"""Audit the accepted v002, physical ownership, and byte-identical relocation plan."""
import hashlib,json,struct,sys
from pathlib import Path
from capstone import Cs,CS_ARCH_MIPS,CS_MODE_MIPS32,CS_MODE_LITTLE_ENDIAN
from w_font import ROOT,INV,Rmd,FontTexture
from w_iso9660 import snapshot,owners,need,SECTOR
sys.path.insert(0,str(INV))
from probe_resources import Archive
import slz

WORK=ROOT/'work/font_relocation_probe'
SOURCE=ROOT/'build/NPJH50618_zhCN_early_sample_v002.iso'
SOURCE_SHA='c837f8ae25a35c91eaf9f9e85dff52ac2b15374421f02f5077a082a00c978a58'
INSTALL='/PSP_GAME/INSDIR/INSDATA.DNS'
PACKAGE='/PSP_GAME/USRDIR/DA2File_psp_ins.cpk'

def filehash(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while block:=f.read(4*1024*1024):h.update(block)
    return h.hexdigest()

def regionhash(f,pos,size):
    h=hashlib.sha256();f.seek(pos)
    while size:
        block=f.read(min(size,4*1024*1024));need(bool(block),'short region');h.update(block);size-=len(block)
    return h.hexdigest()

def main():
    WORK.mkdir(exist_ok=True);need(filehash(SOURCE)==SOURCE_SHA,'accepted v002 differs')
    inv=json.loads((INV/'iso_inventory.json').read_text(encoding='utf8'))
    with SOURCE.open('rb') as f:
        records,ranges=snapshot(f,SOURCE.stat().st_size);install=records[INSTALL];package=records[PACKAGE]
        need(owners(ranges,install.allocation)==[INSTALL],'installation sectors are shared')
        need(owners(ranges,package.allocation)==[PACKAGE],'old package sectors are shared')
        need(package.size<=install.size and package.size%SECTOR==0,'package does not fit')
        target=(install.allocation[0],install.allocation[0]+package.size)
        need(target[1]<=install.allocation[1],'relocated extent exceeds candidate')
        item={'path':PACKAGE,'lba':package.lba,'size':package.size};a=Archive(f,item)
        member=a.extract('49080');m=a.members['49080'];selected=[]
        for entry in (1,2,12,13):
            tag,ident,size,offset=struct.unpack_from('<4sIII',member,32+entry*32)
            raw=slz.decompress(member,offset);need(len(raw)==size,'RMD declared size differs')
            rec={'entry':entry,'tag':tag[::-1].decode(),'raw_bytes':size,'raw_sha256':hashlib.sha256(raw).hexdigest(),
                 'member_offset':offset,'cpk_offset':m['offset']+offset,
                 'old_iso_offset':a.base+m['offset']+offset,'new_iso_offset':target[0]+m['offset']+offset}
            if tag==b'TDMR':
                t=FontTexture(raw);rec['atlas']=[t.width,t.height];rec['pixel_format']='linear 4bpp / RGBA4444 CLUT'
            else:
                r=Rmd(raw);rec.update(cell=r.cell,glyph_records=r.glyph_count,messages=r.msg_count)
            selected.append(rec)
        cpks=[]
        for p in (PACKAGE,'/PSP_GAME/USRDIR/DA2File_psp.cpk'):
            r=records[p];cpks.append({'path':p,'lba':r.lba,'size':r.size,'sha256':regionhash(f,r.lba*SECTOR,r.size)})
        old=(a.base+m['offset'],a.base+m['offset']+m['stored_size'])
        need([k for k,x in a.members.items() if a.base+x['offset']<old[1] and old[0]<a.base+x['offset']+x['stored_size']]==['49080'],'diagnostic member overlaps another member')
    elf=(WORK/'EBOOT.elf').read_bytes();delta=0x8803028
    need(elf[:4]==b'\x7fELF','decrypted executable unavailable')
    literals={0x08be0514:'disc0:/PSP_GAME/USRDIR/',0x08be5ae0:'DA2File_psp.cpk',0x08be5af0:'DA2File_psp_ins.cpk',0x08be5b10:'INSDATA.DNS',0x08be6074:'ms0:/psp/SAVEDATA/NPJH50618DAT/'}
    for addr,text in literals.items():need(elf[addr-delta:addr-delta+len(text)+1]==text.encode()+b'\0','loader literal differs')
    # Machine-code evidence is recorded, not patched; function labels are analysis labels.
    spans={'disc_base_path':(0x880476c,0x880479c),'disc_path_builder':(0x8823698,0x8823728),
           'install_path_builder':(0x8823728,0x88237b0),'bind_two_disc_cpks':(0x8822688,0x882287c),
           'optional_installed_binding':(0x882287c,0x8822b10),'stat_wrapper':(0x8968a3c,0x8968aac),
           'set_binding_priority':(0x8a5e370,0x8a5e3f8),'priority_list_sort':(0x8a59e08,0x8a59edc),
           'mron_validate_and_tag_id_lookup':(0x8822b2c,0x8822bfc)}
    md=Cs(CS_ARCH_MIPS,CS_MODE_MIPS32|CS_MODE_LITTLE_ENDIAN);md.skipdata=True
    text=[]
    for label,(start,end) in spans.items():
        text.append('\n'+label)
        text.extend(f'{i.address:08x} {i.mnemonic:8} {i.op_str}' for i in md.disasm(elf[start-delta:end-delta],start))
    (WORK/'loader_evidence.asm.txt').write_text('\n'.join(text),encoding='utf8')
    report={'source':str(SOURCE),'source_sha256':SOURCE_SHA,'accepted_by_user':'2026-11-16: v002 passed; device not specified',
            'iso_bytes':SOURCE.stat().st_size,'files':sum(not r.data[25]&2 for r in records.values()),
            'install':{'path':INSTALL,'record_offset':install.offset,'lba':install.lba,'size':install.size,'allocation':install.allocation,'owners':owners(ranges,install.allocation)},
            'package':{'path':PACKAGE,'record_offset':package.offset,'lba':package.lba,'size':package.size,'allocation':package.allocation,'members':len(a.members),'owners':owners(ranges,package.allocation)},
            'proposed_new_allocation':target,'remaining_install_bytes':install.allocation[1]-target[1],
            'cpks':cpks,'selected_font_resources':selected,'selected_member':m,'diagnostic_clear_old_member':old,
            'decrypted_elf_sha256':hashlib.sha256(elf).hexdigest(),'loader_literals':{hex(a):s for a,s in literals.items()},
            'loader_disassembly_spans':{k:[hex(a),hex(b)] for k,(a,b) in spans.items()},
            'decision':'whole CPK byte-identical relocation via ISO9660 record; no CPK/MRON/font/program changes',
            'runtime_passed':False,'static_ready':True,'runtime_gates':['isolated empty memory stick','skip installation','cold boot','read trace reaches moved ID 49080 and target dialogue displays']}
    (WORK/'investigation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    (WORK/'sector_owners.json').write_text(json.dumps(ranges,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:report[k] for k in ('source_sha256','install','package','proposed_new_allocation','remaining_install_bytes','selected_font_resources','static_ready')},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
