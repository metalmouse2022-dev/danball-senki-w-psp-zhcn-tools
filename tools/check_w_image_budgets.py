"""Compress staged native image edits without exceeding any original IMAG stream."""
from pathlib import Path
import json
from collections import defaultdict
from inventory_w_whiteblocks import ROOT,Archive,snapshot,entries,payload,decode,seek_starts,sha
from build_w_full import compress_words,slz
from w_slz_opt import compress
from w_font import need

WORK=ROOT/'work/images_v007'
BASE=ROOT/'build/NPJH50618_zhCN_full_v006.iso'


def main():
    (WORK/'packed').mkdir(exist_ok=True)
    inv=json.loads((WORK/'inventory.json').read_text('utf8'))
    by_uid=defaultdict(list)
    for r in inv['entries']:by_uid[r['uid']].append(r)
    good=[];failed=[];unchanged=[];cache={}
    previous=WORK/'budget_report.json'
    old=json.loads(previous.read_text('utf8')) if previous.exists() else {'passed':[]}
    cached={r['source']:r for r in old['passed']}
    with BASE.open('rb') as f:
        files,_=snapshot(f,BASE.stat().st_size)
        arcs={('ins' if '_ins.cpk' in p else 'main'):Archive(f,dict(path=p,lba=r.lba,size=r.size)) for p,r in files.items() if p.endswith('.cpk')}
        def get(source):
            kind,member,*parts=source.split('/')
            if (kind,member) not in cache:cache[kind,member]=arcs[kind].extract(member)
            data=cache[kind,member]
            for part in parts[:-1]:
                if part.startswith('s'):
                    start=int(part[1:])*2048;ss=seek_starts(data);i=ss.index(start)
                    data=data[start:ss[i+1] if i+1<len(ss) else len(data)]
                else:data=decode(payload(data,entries(data)[int(part)]))
            return payload(data,entries(data)[int(parts[-1])])
        rendered=json.loads((WORK/'render_report.json').read_text('utf8'))['images']
        for r in rendered:
            uid=r['uid'];new=(WORK/'edited_raw'/f'{uid:04d}.bin').read_bytes()
            if new==(WORK/'raw'/f'{uid:04d}.bin').read_bytes():
                unchanged.append({'uid':uid,'reason':'native payload unchanged'});continue
            for origin in by_uid[uid]:
                packed=get(origin['source']);need(sha(decode(packed))==origin['sha256'],'image source changed')
                prior=cached.get(origin['source'])
                if prior and prior['raw_sha256']==sha(new) and prior['before_packed_sha256']==sha(packed):
                    p=Path(prior['file'])
                    if p.exists() and len(p.read_bytes())<=len(packed) and decode(p.read_bytes())==new:
                        good.append({**prior,'cached':True});continue
                if packed[:3]==b'SLZ':
                    if packed[3]==2:encoded=compress(new,packed[:32])
                    elif packed[3]==3:encoded=compress_words(new,packed[:32])
                    else:encoded=slz.compress(new,typ=packed[3],template=packed[:32])
                    need(decode(encoded)==new,'SLZ readback differs')
                else:encoded=new
                row={'uid':uid,'source':origin['source'],'old_packed':len(packed),'packed':len(encoded),
                     'old_raw':origin['raw_size'],'raw':len(new),'raw_sha256':sha(new)}
                if len(encoded)>len(packed) or len(new)>origin['raw_size']:
                    row['over_by']=len(encoded)-len(packed);failed.append(row);continue
                path=WORK/'packed'/(origin['source'].replace('/','_')+'.bin');path.write_bytes(encoded)
                row['file']=str(path);row['before_packed_sha256']=sha(packed);good.append(row)
    (WORK/'budget_report.json').write_text(json.dumps({'passed':good,'failed':failed,'unchanged':unchanged},ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'passed':len(good),'failed':len(failed),'unchanged':len(unchanged),'failures':failed},ensure_ascii=False))


if __name__=='__main__':main()
