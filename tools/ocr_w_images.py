"""Local Japanese-text candidate detection; OCR is evidence, never a final edit map."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import re
import zipfile
import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

from w_font import ROOT

WORK=ROOT/'work/images_v007'


def main():
    model=WORK/'models/ch_PP-OCRv4_det_infer.onnx'
    model.parent.mkdir(exist_ok=True)
    if not model.exists():
        with zipfile.ZipFile(WORK/'packages/rapidocr_onnxruntime-1.4.4-py3-none-any.whl') as z:
            model.write_bytes(z.read('rapidocr_onnxruntime/models/ch_PP-OCRv4_det_infer.onnx'))
    opt=ort.SessionOptions();opt.intra_op_num_threads=1;opt.inter_op_num_threads=1;opt.log_severity_level=3
    det=ort.InferenceSession(str(model),sess_options=opt,providers=['CPUExecutionProvider'])
    rec=ort.InferenceSession(str(ROOT/'work/full_glyph_review/paddle/PP-OCRv5_mobile_rec.onnx'),sess_options=opt,providers=['CPUExecutionProvider'])
    vocab=['']+json.loads((ROOT/'work/full_glyph_review/paddle/PP-OCRv5_mobile_rec.dict.json').read_text('utf8'))+[' ']
    det_name=det.get_inputs()[0].name;rec_name=rec.get_inputs()[0].name
    def process(uid):
        rgba=np.asarray(Image.open(WORK/'png'/f'{uid:04d}.png').convert('RGBA'))
        h,w=rgba.shape[:2]
        opaque=rgba[rgba[:,:,3]>128,:3]
        bg=240 if len(opaque) and np.median(opaque)<70 else 32
        alpha=rgba[:,:,3:4].astype(np.float32)/255
        rgb=(rgba[:,:,:3]*alpha+bg*(1-alpha)).astype(np.uint8)
        bgr=rgb[:,:,::-1]
        scale=min(3,768/max(h,w))
        dw,dh=max(32,round(w*scale/32)*32),max(32,round(h*scale/32)*32)
        inp=cv2.resize(bgr,(dw,dh)).astype(np.float32)/127.5-1
        score=det.run(None,{det_name:inp.transpose(2,0,1)[None]})[0][0,0]
        contours,_=cv2.findContours((score>0.3).astype(np.uint8),cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
        crops=[];boxes=[]
        for contour in contours:
            x,y,bw,bh=cv2.boundingRect(contour)
            if min(bw,bh)<3 or bw*bh<25:continue
            mask=np.zeros((bh,bw),np.uint8)
            cv2.drawContours(mask,[contour-np.array([[[x,y]]])],-1,1,-1)
            conf=float(cv2.mean(score[y:y+bh,x:x+bw],mask)[0])
            if conf<0.55:continue
            pad=max(2,round(min(bw,bh)*0.32))
            x0=max(0,int((x-pad)*w/dw));x1=min(w,int(np.ceil((x+bw+pad)*w/dw)))
            y0=max(0,int((y-pad)*h/dh));y1=min(h,int(np.ceil((y+bh+pad)*h/dh)))
            if y1-y0<4 or x1-x0<3:continue
            crop=bgr[y0:y1,x0:x1]
            if crop.shape[0]>crop.shape[1]*1.6:crop=cv2.rotate(crop,cv2.ROTATE_90_CLOCKWISE)
            width=min(1536,max(16,round(crop.shape[1]*48/crop.shape[0])))
            crops.append(cv2.resize(crop,(width,48)).transpose(2,0,1))
            boxes.append(([x0,y0,x1,y1],conf))
        out=[]
        for start in range(0,len(crops),16):
            batch=crops[start:start+16];width=max(c.shape[2] for c in batch)
            data=np.zeros((len(batch),3,48,width),np.float32)
            for i,c in enumerate(batch):data[i,:,:,:c.shape[2]]=c.astype(np.float32)/127.5-1
            scores=rec.run(None,{rec_name:data})[0]
            for n,probs in enumerate(scores):
                ids=probs.argmax(1);confs=probs.max(1);last=0;chars=[];ps=[]
                for idx,p in zip(ids,confs):
                    if idx and idx!=last:chars.append(vocab[idx]);ps.append(float(p))
                    last=idx
                text=''.join(chars)
                if text:out.append({'box':boxes[start+n][0],'text':text,'confidence':sum(ps)/len(ps),
                                    'detection_confidence':boxes[start+n][1]})
        jp=[r for r in out if re.search('[\u3040-\u30ff\u4e00-\u9fff]',r['text']) and r['confidence']>=0.6]
        return {'uid':uid,'lines':out,'japanese_candidates':jp}
    inventory=json.loads((WORK/'inventory.json').read_text('utf8'))
    path=WORK/'ocr.jsonl';done=set()
    if path.exists():
        done={json.loads(s)['uid'] for s in path.read_text('utf8').splitlines() if s}
    todo=[r['uid'] for r in inventory['unique'] if r['uid'] not in done]
    with path.open('a',encoding='utf8') as f,ThreadPoolExecutor(max_workers=4) as pool:
        for i,result in enumerate(pool.map(process,todo)):
            f.write(json.dumps(result,ensure_ascii=False)+'\n');f.flush()
            if i%100==0:print('OCR',len(done)+i+1,'/',len(inventory['unique']),flush=True)
    all_rows=[json.loads(s) for s in path.read_text('utf8').splitlines() if s]
    (WORK/'ocr_candidates.json').write_text(json.dumps([r for r in all_rows if r['japanese_candidates']],ensure_ascii=False,indent=2),encoding='utf8')
    print('candidate images',sum(bool(r['japanese_candidates']) for r in all_rows),flush=True)


if __name__=='__main__':main()
