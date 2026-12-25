"""Extract a bounded set of W RMD/RMDT pairs without touching the ISO."""
from pathlib import Path
import json
import struct
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
INV = ROOT / 'work/investigation_20261116'
OUT = ROOT / 'work/font_probe_v001'
sys.path.insert(0, str(INV))
sys.path.insert(0, str(INV / 'references/wars'))
from probe_resources import Archive
from rmd import Rmd
import slz


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    entries = json.loads((INV/'mron_inventory.json').read_text(encoding='utf8'))['entries']
    picks = [r for r in entries if r['cpk'] == 'DA2File_psp.cpk' and r['tag'] == 'RMD-']
    picks += [r for r in entries if r['cpk'].endswith('_ins.cpk') and r['tag']=='RMD-' and
              ((r['id']==1047) or (r['id'] in (1049,1110) and r['id2']==0))]
    for lo,hi in [(49000,50000),(51000,52000),(52000,53000),(55000,56000)]:
        picks.append(next(r for r in entries if r['tag']=='RMD-' and lo<=r['id']<hi))
    assert len(picks)==16
    inv=json.loads((INV/'iso_inventory.json').read_text(encoding='utf8'))
    result=[]
    with (ROOT/'3078.iso').open('rb') as stream:
        archives={Path(i['path']).name:Archive(stream,i) for i in inv['files'] if i['path'].endswith('.cpk')}
        cached={}
        for row in picks:
            key=(row['cpk'],row['id'])
            if key not in cached:
                cached[key]=archives[key[0]].extract(str(key[1]))
            data=cached[key]
            tex=next(r for r in entries if r['cpk']==row['cpk'] and r['id']==row['id'] and
                     r['tag']=='RMDT' and r['id1']==row['id1'] and r['id2']==row['id2'])
            prefix=f"{'ins' if '_ins' in row['cpk'] else 'main'}_{row['id']}_{row['entry']}"
            info={'name':prefix,'rmd_source':row,'rmdt_source':tex}
            for r,typ in [(row,'rmd'),(tex,'rmdt')]:
                offset=r['offset'];size=struct.unpack_from('<I',data,offset+8)[0]+32
                decoded=slz.decompress(data[offset:offset+size])
                assert len(decoded)==r['unpacked_size']
                (OUT/f'{prefix}.{typ}').write_bytes(decoded)
                if typ=='rmd':
                    font=Rmd(decoded)
                    info.update(cell=font.cell,atlas=[font.atlas_w,font.atlas_h],glyphs=font.glyph_count,messages=font.msg_count)
                else:
                    info.update(texture_bytes=len(decoded),texture_header=decoded[:0x100].hex(),
                                width=struct.unpack_from('<H',decoded,0x38)[0],height=struct.unpack_from('<H',decoded,0x3a)[0])
            result.append(info)
    (OUT/'pairs.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps([{k:v for k,v in r.items() if k not in ('rmd_source','rmdt_source','texture_header')} for r in result],indent=2))


if __name__=='__main__':
    main()
