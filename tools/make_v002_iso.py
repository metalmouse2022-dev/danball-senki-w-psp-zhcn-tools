"""Apply verified early-menu/dialogue members to the intact v001 baseline."""
import json,hashlib,sys,struct,shutil
from pathlib import Path
from w_font import ROOT,INV,Rmd,need
sys.path.insert(0,str(INV))
from probe_resources import Archive
import slz


def main():
    work=ROOT/'work/sample_v002';build=ROOT/'build'
    baseline=json.loads((build/'NPJH50618_zhCN_font_sample_v001_audit.json').read_text(encoding='utf8'))
    source=Path(baseline['iso']);target=build/'NPJH50618_zhCN_early_sample_v002.iso';partial=target.with_suffix('.iso.partial')
    need(not target.exists() and not partial.exists(),'output already exists; do not overwrite a delivered build')
    need(shutil.disk_usage(build).free>source.stat().st_size+1048576,'insufficient disk space')
    regions=json.loads((work/'patch_regions.json').read_text(encoding='utf8'))
    regions.sort(key=lambda r:r['iso_offset'])
    payloads=[(work/r['file']).read_bytes() for r in regions]
    for r,data in zip(regions,payloads):need(len(data)==r['size'] and hashlib.sha256(data).hexdigest()==r['sha256'],'resource receipt differs')
    for a,b in zip(regions,regions[1:]):need(a['iso_offset']+a['size']<=b['iso_offset'],'overlapping patch regions')
    with source.open('rb') as stream:
        for r in regions:
            stream.seek(r['iso_offset']);need(hashlib.sha256(stream.read(r['size'])).hexdigest()==r['original_sha256'],'baseline target resource differs')
    oldhash=hashlib.sha256();newhash=hashlib.sha256();pos=0
    with source.open('rb') as src,partial.open('xb') as dst:
        while chunk:=src.read(4*1024*1024):
            oldhash.update(chunk)
            for r,data in zip(regions,payloads):
                a=max(pos,r['iso_offset']);b=min(pos+len(chunk),r['iso_offset']+r['size'])
                if a<b:chunk=chunk[:a-pos]+data[a-r['iso_offset']:b-r['iso_offset']]+chunk[b-pos:]
            dst.write(chunk);newhash.update(chunk);pos+=len(chunk)
    need(oldhash.hexdigest()==baseline['sha256'],'v001 baseline hash changed')
    need(pos==baseline['bytes'],'ISO size changed')
    # Independent full readback; all bytes outside the three members must match v001.
    checkhash=hashlib.sha256();pos=0
    with source.open('rb') as src,partial.open('rb') as dst:
        while old:=src.read(4*1024*1024):
            new=dst.read(len(old));need(len(new)==len(old),'short output');checkhash.update(new)
            expected=old
            for r,data in zip(regions,payloads):
                a=max(pos,r['iso_offset']);b=min(pos+len(old),r['iso_offset']+r['size'])
                if a<b:expected=expected[:a-pos]+data[a-r['iso_offset']:b-r['iso_offset']]+expected[b-pos:]
            need(new==expected,'unexpected final ISO byte difference');pos+=len(old)
        need(not dst.read(1),'trailing ISO data')
    need(checkhash.hexdigest()==newhash.hexdigest(),'ISO write/read hash differs')
    inv=json.loads((INV/'iso_inventory.json').read_text(encoding='utf8'))
    reports=json.loads((work/'resource_report.json').read_text(encoding='utf8'));verified=[];refreshed=[]
    with partial.open('rb') as stream:
        for reg in regions:
            item=next(x for x in inv['files'] if Path(x['path']).name==reg['cpk'])
            member=Archive(stream,item).extract(str(reg['id']))
            need(hashlib.sha256(member).hexdigest()==reg['sha256'],'final CPK extraction differs')
            for entry in reg['entries']:
                _,_,size,start=struct.unpack_from('<4sIII',member,32+entry['entry']*32)
                actual=slz.decompress(member,start);expected=(work/(entry['name']+'.'+entry['ext'])).read_bytes()
                need(actual==expected and len(actual)==size,'final payload readback differs')
                if entry['ext']=='rmd':
                    report=next(r for r in reports if r['name']==entry['name']);inverse={301+i:c for c,i in report['chars'].items()}
                    font=Rmd(actual);selected={m['message_id']:m for m in report['messages']}
                    for mid,off,_,_ in font.messages():
                        if mid in selected:
                            text=''.join(inverse[t[1]] if t[0]=='g' else '\n' if t[1]==0 else '' for t in font.tokens(off))
                            need(text==selected[mid]['zh'],'final ISO Chinese text differs')
                            receipt={'name':entry['name'],'message_id':mid,'zh':text}
                            (refreshed if report.get('inherited_font_refresh') else verified).append(receipt)
    need(len(verified)==7,'some screenshot targets were skipped')
    need(len(refreshed)==13,'some inherited 10px labels were skipped')
    partial.rename(target)
    report={'iso':str(target),'bytes':pos,'sha256':checkhash.hexdigest(),'baseline':str(source),'baseline_sha256':oldhash.hexdigest(),
            'new_messages':verified,'inherited_10px_messages':refreshed,
            'v001_byte_exact_outside_three_modified_members':True,'v001_text_and_14px_resources_preserved':True,'runtime_passed':False,
            'user_reported_v001_yes_no_display_ok':True,'new_resource_groups':regions,
            'limitations':['v002 runtime not tested','Font alpha quantization affects the four screenshot-related local atlases',
                           'Installation cache precedence not verified']}
    (build/'NPJH50618_zhCN_early_sample_v002_audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('new_resource_groups','new_messages','inherited_10px_messages')},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
