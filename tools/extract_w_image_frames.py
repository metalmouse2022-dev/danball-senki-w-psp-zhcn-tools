"""Read native ATD sprite rectangles, avoiding guessed text boundaries."""
import json
import struct
from pathlib import Path
import numpy as np
import onnxruntime as ort
import cv2
from PIL import Image,ImageDraw
from inventory_w_whiteblocks import ROOT,Archive,snapshot,entries,payload,decode,seek_starts
from w_font import need

WORK=ROOT/'work/images_v007'
UIDS=[1,2,8,9,20,21,23,24,25,28,2049,2054,2055,2058,2059,2060,2061]


def main():
    (WORK/'frames').mkdir(exist_ok=True)
    inv=json.loads((WORK/'inventory.json').read_text('utf8'))
    unique={r['uid']:r for r in inv['unique']}
    opt=ort.SessionOptions();opt.intra_op_num_threads=2;opt.log_severity_level=3
    sess=ort.InferenceSession(str(ROOT/'work/full_glyph_review/paddle/PP-OCRv5_mobile_rec.onnx'),sess_options=opt,providers=['CPUExecutionProvider'])
    name=sess.get_inputs()[0].name
    vocab=['']+json.loads((ROOT/'work/full_glyph_review/paddle/PP-OCRv5_mobile_rec.dict.json').read_text('utf8'))+[' ']
    result=[]
    base=ROOT/'build/NPJH50618_zhCN_full_v006.iso'
    with base.open('rb') as f:
        files,_=snapshot(f,base.stat().st_size)
        arcs={('ins' if '_ins.cpk' in p else 'main'):Archive(f,dict(path=p,lba=r.lba,size=r.size)) for p,r in files.items() if p.endswith('.cpk')}
        for uid in UIDS:
            source=unique[uid]['first_source'];kind,member,*parts=source.split('/')
            data=arcs[kind].extract(member)
            for part in parts[:-1]:
                if part.startswith('s'):
                    start=int(part[1:])*2048;starts=seek_starts(data);i=starts.index(start)
                    data=data[start:starts[i+1] if i+1<len(starts) else len(data)]
                else:data=decode(payload(data,entries(data)[int(part)]))
            es=entries(data);ident=es[int(parts[-1])][1]
            atds=[i for i,e in enumerate(es) if e[:2]==(b'-DTA',ident)]
            image=Image.open(WORK/'png'/f'{uid:04d}.png').convert('RGBA')
            for atd_index in atds:
                raw=decode(payload(data,es[atd_index]));need(raw[:4]==b' DTA','unsupported ATD')
                count=struct.unpack_from('<I',raw,20)[0];w,h=struct.unpack_from('<ff',raw,24)
                need(len(raw)==32+28*count and [int(w),int(h)]==list(image.size),'ATD size differs')
                frames=[]
                for i in range(count):
                    uv=struct.unpack_from('<4f',raw,32+i*28)
                    rect=[round(uv[0]*w),round(uv[1]*h),round(uv[2]*w),round(uv[3]*h)]
                    x0,y0,x1,y1=rect
                    need(x0<x1 and y0<y1,f'nonpositive native frame uid={uid} frame={i} rect={rect}')
                    crop=image.crop(rect);bg=Image.new('RGBA',crop.size,(40,40,48,255));bg.alpha_composite(crop)
                    arr=np.array(bg.convert('RGB'))[:,:,::-1]
                    cw=min(1536,max(16,round(arr.shape[1]*48/arr.shape[0])))
                    arr=cv2.resize(arr,(cw,48)).astype(np.float32)/127.5-1
                    probs=sess.run(None,{name:arr.transpose(2,0,1)[None]})[0][0]
                    ids=probs.argmax(1);ps=probs.max(1);last=0;text=[];scores=[]
                    for k,p in zip(ids,ps):
                        if k and k!=last:text.append(vocab[k]);scores.append(float(p))
                        last=k
                    frames.append({'uid':uid,'frame':i,'rect':rect,'ocr':''.join(text),
                                   'confidence':sum(scores)/len(scores) if scores else 0,
                                   'outside_texture':not (0<=x0<x1<=w and 0<=y0<y1<=h)})
                result+=frames
                for page,start in enumerate(range(0,count,60)):
                    canvas=Image.new('RGB',(1500,10*72),(40,40,48));draw=ImageDraw.Draw(canvas)
                    for j,row in enumerate(frames[start:start+60]):
                        crop=image.crop(row['rect']);scale=min(3,220/crop.width,46/crop.height)
                        crop=crop.resize((max(1,int(crop.width*scale)),max(1,int(crop.height*scale))),Image.Resampling.NEAREST)
                        x=j%6*250;y=j//6*72
                        draw.text((x+3,y),f"{uid}/{row['frame']} {row['rect']}",fill='white')
                        canvas.paste(crop,(x+3,y+19),crop)
                    canvas.save(WORK/'frames'/f'{uid}_{page}.png')
    (WORK/'frames.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print('native frames',len(result))


if __name__=='__main__':main()
