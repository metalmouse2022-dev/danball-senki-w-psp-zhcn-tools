"""Repack the 8 modified payloads in their existing MRON slots, then verify."""
import json,struct,hashlib,sys
from pathlib import Path
from w_font import ROOT,INV,need

sys.path.insert(0,str(INV))
from probe_resources import Archive
from probe_slz import decode_slz
import slz
from w_slz_opt import compress

OUT=ROOT/'work/sample_v001'


def main():
    iso=json.loads((INV/'iso_inventory.json').read_text(encoding='utf8'))
    item=next(x for x in iso['files'] if x['path'].endswith('/DA2File_psp.cpk'))
    with (ROOT/'3078.iso').open('rb') as stream:
        cpk=Archive(stream,item);member=cpk.members['1000'];original=cpk.extract('1000')
    count=struct.unpack_from('<I',original,8)[0]
    entries=[struct.unpack_from('<4sIII',original,32+i*32) for i in range(count)]
    need(original[:8]==b'MRON3.00','invalid MRON')
    selected={}
    for index in (89,91,99,101):
        selected[index]=(OUT/f'main_1000_{index}.rmd').read_bytes()
        selected[index-1]=(OUT/f'main_1000_{index}.rmdt').read_bytes()
    out=bytearray(original);report=[]
    for i,data in sorted(selected.items()):
        tag,eid,raw_size,start=entries[i]
        end=min([e[3] for e in entries if e[3]>start]+[len(original)])
        hdr=original[start:start+32];need(hdr[:3]==b'SLZ','missing SLZ')
        old_length=struct.unpack_from('<I',hdr,8)[0]+32
        need(hdr[3]==2,'native SLZ type not supported by this writer')
        packed=compress(data,hdr)
        (OUT/f'entry_{i}.slz').write_bytes(packed)
        decoded,_=decode_slz(packed)
        need(decoded==data and slz.decompress(packed)==data,'compressed payload readback differs')
        rep={'entry':i,'tag':tag[::-1].decode(),'slz_type':hdr[3],'old_packed_bytes':old_length,'new_packed_bytes':len(packed),
             'slot_bytes':end-start,'old_raw_bytes':raw_size,'new_raw_bytes':len(data),'two_decoders_match':True,
             'fits_original_slot':len(packed)<=end-start}
        report.append(rep)
        print(json.dumps(rep),flush=True)
        # Images must not grow in either unpacked or packed form.
        need(tag!=b'TDMR' or (len(data)<=raw_size and len(packed)<=old_length),'image exceeds original file size')
        need(len(packed)<=end-start,'compressed payload exceeds original MRON slot')
        out[start:end]=packed+bytes(end-start-len(packed))
        struct.pack_into('<I',out,32+i*32+8,len(data))
    # All entry offsets and all untouched entry allocations remain byte-identical.
    for i,(tag,eid,size,start) in enumerate(entries):
        end=min([e[3] for e in entries if e[3]>start]+[len(original)])
        newtag,newid,newsize,newstart=struct.unpack_from('<4sIII',out,32+i*32)
        need((newtag,newid,newstart)==(tag,eid,start),'MRON entry identity/offset changed')
        if i not in selected:
            need(newsize==size and out[start:end]==original[start:end],'non-target MRON entry changed')
        else:need(slz.decompress(out,start)==selected[i],'MRON payload readback differs')
    need(len(out)==len(original),'MRON size changed')
    (OUT/'main_1000_patched.mron').write_bytes(out)
    report={'entries':report,'mron_bytes':len(out),'iso_offset':item['lba']*2048+member['offset'],
            'all_member_offsets_unchanged':True,'unchanged_entries_checked':count-len(selected),
            'original_mron_sha256':hashlib.sha256(original).hexdigest(),'patched_mron_sha256':hashlib.sha256(out).hexdigest(),
            'runtime_passed':False}
    (OUT/'packing_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')


if __name__=='__main__':main()
