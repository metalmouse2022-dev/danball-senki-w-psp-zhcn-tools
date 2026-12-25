"""Create a separate v001 ISO, verify source hash and read back all edits."""
import json,hashlib,struct,shutil,sys
from pathlib import Path
from w_font import ROOT,INV,need

sys.path.insert(0,str(INV))
from probe_resources import Archive
import slz


def main():
    work=ROOT/'work/sample_v001';build=ROOT/'build';build.mkdir(exist_ok=True)
    inv=json.loads((INV/'iso_inventory.json').read_text(encoding='utf8'))
    report=json.loads((work/'packing_report.json').read_text(encoding='utf8'))
    source=ROOT/'3078.iso';target=build/'NPJH50618_zhCN_font_sample_v001.iso'
    temporary=target.with_suffix('.iso.partial')
    need(not target.exists() and not temporary.exists(),'output already exists; use a new version')
    need(shutil.disk_usage(build).free>source.stat().st_size+1048576,'insufficient disk space')
    patch=(work/'main_1000_patched.mron').read_bytes();offset=report['iso_offset'];end=offset+len(patch)
    need(hashlib.sha256(patch).hexdigest()==report['patched_mron_sha256'],'packed resource hash differs')
    source_hash=hashlib.sha256();written_hash=hashlib.sha256();pos=0
    with source.open('rb') as src,temporary.open('xb') as dst:
        while chunk:=src.read(4*1024*1024):
            source_hash.update(chunk)
            a=max(pos,offset);b=min(pos+len(chunk),end)
            if a<b:chunk=chunk[:a-pos]+patch[a-offset:b-offset]+chunk[b-pos:]
            dst.write(chunk);written_hash.update(chunk);pos+=len(chunk)
    need(source_hash.hexdigest()==inv['summary']['sha256'],'original ISO does not match recorded base')
    need(pos==inv['summary']['bytes'],'ISO byte size differs')
    # Reopen both files: outside the single allowed MRON region must be exact.
    actual_hash=hashlib.sha256();pos=0
    with source.open('rb') as src,temporary.open('rb') as dst:
        while original:=src.read(4*1024*1024):
            actual=dst.read(len(original));need(len(actual)==len(original),'short output ISO')
            actual_hash.update(actual);a=max(pos,offset);b=min(pos+len(original),end)
            if a<b:
                need(actual[:a-pos]==original[:a-pos] and actual[b-pos:]==original[b-pos:],'outside patch region changed')
                need(actual[a-pos:b-pos]==patch[a-offset:b-offset],'ISO patch readback differs')
            else:need(actual==original,'outside patch region changed')
            pos+=len(original)
        need(not dst.read(1),'trailing ISO bytes')
    need(actual_hash.hexdigest()==written_hash.hexdigest(),'written/read-back ISO hash differs')
    item=next(x for x in inv['files'] if x['path'].endswith('/DA2File_psp.cpk'))
    with temporary.open('rb') as stream:
        actual=Archive(stream,item).extract('1000')
    need(actual==patch,'final ISO CPK member differs')
    readbacks=[]
    for row in report['entries']:
        index=row['entry'];_,_,rawsize,start=struct.unpack_from('<4sIII',actual,32+index*32)
        rmd_index=index if index%2 else index+1
        ext='rmd' if index%2 else 'rmdt'
        expected=(work/f'main_1000_{rmd_index}.{ext}').read_bytes()
        decoded=slz.decompress(actual,start)
        need(decoded==expected and len(decoded)==rawsize,'final ISO resource readback differs')
        readbacks.append({'entry':index,'bytes':rawsize,'sha256':hashlib.sha256(decoded).hexdigest()})
    temporary.rename(target)
    audit={'iso':str(target),'bytes':target.stat().st_size,'sha256':actual_hash.hexdigest(),
           'original_sha256':source_hash.hexdigest(),'outside_target_mron_byte_identical':True,
           'cpk_and_iso_metadata_unchanged':True,'resources_read_back':readbacks,'runtime_passed':False,
           'unique_translations':13,'message_occurrences':26,
           'limitations':['No emulator or hardware test','10px glyph UV height is 11px; vertical fit pending',
                          'Installation-data precedence not tested','Only selected local fonts and messages patched']}
    (build/'NPJH50618_zhCN_font_sample_v001_audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in audit.items() if k!='resources_read_back'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
