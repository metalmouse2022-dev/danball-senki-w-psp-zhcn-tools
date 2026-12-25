"""Locate the user-supplied early-game dialogue in original RMD streams."""
import json,sys,struct,time
from pathlib import Path
from w_font import ROOT,INV,Rmd,text_preview,encode_tokens
sys.path.insert(0,str(INV))
from probe_resources import Archive
import slz

OUT=ROOT/'work/early_v002'


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    inv=json.loads((INV/'iso_inventory.json').read_text(encoding='utf8'))
    entries=json.loads((INV/'mron_inventory.json').read_text(encoding='utf8'))['entries']
    rows=[r for r in entries if r['tag']=='RMD-']
    hits=[];errors=[];total=0;start=time.monotonic()
    with (ROOT/'3078.iso').open('rb') as stream:
        archives={Path(i['path']).name:Archive(stream,i) for i in inv['files'] if i['path'].endswith('.cpk')}
        for n,row in enumerate(rows):
            a=archives[row['cpk']];m=a.members[str(row['id'])];off=m['offset']+row['offset']
            head=a.read(off,32);packed=a.read(off,32+struct.unpack_from('<I',head,8)[0])
            try:
                data=slz.decompress(packed);r=Rmd(data)
                for mid,pos,w,h in r.messages():
                    text=text_preview(r,pos,{})
                    total+=1
                    match=('ジオラマ' in text and 'してますよ' in text) or 'このプレイヤー' in text or text in ['はじめから','つづきから','ダウンロード','データインストール'] or (text.startswith('[ruby:てんいん]') and text.endswith('[/ruby]'))
                    if not match:continue
                    name=f"{'ins' if '_ins' in row['cpk'] else 'main'}_{row['id']}_{row['entry']}"
                    (OUT/(name+'.rmd')).write_bytes(data)
                    paired=[t for t in entries if t['cpk']==row['cpk'] and t['id']==row['id'] and t['tag']=='RMDT' and t['id1']==row['id1'] and t['id2']==row['id2']]
                    for t in paired:
                        toff=m['offset']+t['offset'];th=a.read(toff,32)
                        (OUT/(name+'.rmdt')).write_bytes(slz.decompress(a.read(toff,32+struct.unpack_from('<I',th,8)[0])))
                    hit={'name':name,'source':row,'paired':paired,'cell':r.cell,'message_id':mid,'text':text,'width':w,'height':h,
                         'original_hex':encode_tokens(list(r.tokens(pos))).hex()}
                    hits.append(hit);print(json.dumps({k:v for k,v in hit.items() if k in ['name','cell','message_id','text']},ensure_ascii=False),flush=True)
            except (ValueError,IndexError,AssertionError,struct.error) as exc:errors.append({'row':row,'error':str(exc)})
            if (n+1)%200==0:print(f'Scanned {n+1}/{len(rows)} RMD, {total} messages, {len(errors)} errors',flush=True)
    report={'scanned_rmd':len(rows),'messages':total,'hits':hits,'errors':errors,'seconds':time.monotonic()-start}
    (OUT/'locations.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print('DONE',len(hits),len(errors),round(report['seconds'],1))


if __name__=='__main__':main()
