"""Gemini Hydrogen transcription/initial translation of selected local game images.

Images are sent only to the already authorized Google translation service.
Credentials and opaque thought signatures are never printed or recorded.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Lock
import argparse
import base64
import io
import json
import time
from PIL import Image
from api_v002 import request
from w_font import ROOT

WORK=ROOT/'work/images_v007'
LOCK=Lock()


def batch(uids):
    out=WORK/'api'/('images_'+'_'.join(str(x) for x in uids)+'.json')
    if out.exists():return {'cached':True,'uids':uids}
    instructions=('你是PSP《纸箱战机W》简体汉化编辑。逐图读出所有具有意义的日文词句，并给出简洁自然的中文初译。'
                  '图片已将透明区合成深灰色并整数放大，坐标必须返回原始像素坐标。'
                  '每个词句输出uid、ja、zh、box=[左,上,右,下]。box包含日文正文及其注音，但不要覆盖旁边其他词或英文。'
                  '同一行不同按钮须分开。截图里菜单、角色名也识别；开发占位字也识别。'
                  '忽略纯英文、数字、单独字母、装饰图标。日英混合时保留原英文，并给出其中日文部分的子框segments，'
                  'segments为[{ja,zh,box}]，避免原位编辑时重绘英文。纯日文可省略segments。'
                  '只转录确实看见的字；不确定的加uncertain=true，不要猜测。'
                  '统一词汇：カスタマイズ=改装，パーティ=队伍，メンテナンス=保养，LBX保留，'
                  '必殺ファンクション=必杀技，コアパーツ=核心零件，バトルアイテム=战斗道具。'
                  '仅返回JSON数组。不需要客套或绘图。')
    parts=[{'text':instructions}]
    for uid in uids:
        im=Image.open(WORK/'png'/f'{uid:04d}.png').convert('RGBA')
        original=list(im.size)
        bg=Image.new('RGBA',im.size,(40,40,48,255));bg.alpha_composite(im)
        scale=3 if max(im.size)<=512 else 2
        bg=bg.convert('RGB').resize((im.width*scale,im.height*scale),Image.Resampling.NEAREST)
        buffer=io.BytesIO();bg.save(buffer,format='PNG')
        parts += [{'text':f'uid={uid} 原始画布={original[0]}x{original[1]} 坐标按原始画布返回。'},
                  {'inlineData':{'mimeType':'image/png','data':base64.b64encode(buffer.getvalue()).decode()}}]
    with LOCK:
        log=WORK/'api_attempts.json';entries=json.loads(log.read_text('utf8'))
        today=datetime.now().date()
        count=sum(datetime.fromtimestamp(r['time']).date()==today for r in entries)
        if count>=500:raise RuntimeError('Daily 500-request model limit reached')
        entries.append({'time':time.time(),'model':'models/gemini-4-hydrogen','image_uids':uids,'status':'requested'})
        log.write_text(json.dumps(entries,ensure_ascii=False,indent=2),encoding='utf8')
    try:
        data=request('models/gemini-4-hydrogen:generateContent',
                     {'contents':[{'role':'user','parts':parts}],
                      'generationConfig':{'temperature':0.1,'responseMimeType':'application/json',
                                          'maxOutputTokens':8000,'thinkingConfig':{'thinkingLevel':'low'}}},timeout=110)
    except Exception as error:
        result={'uids':uids,'ok':False,'time':time.time(),'error_type':type(error).__name__,
                'status':getattr(error,'status',None),'retry_seconds':getattr(error,'retry_seconds',None),
                'quota_ids':getattr(error,'quota_ids',[])}
        out.with_suffix('.error.json').write_text(json.dumps(result,indent=2),encoding='utf8')
        return result
    candidate=(data.get('candidates') or [{}])[0]
    raw=''.join(p.get('text','') for p in candidate.get('content',{}).get('parts',[]) if not p.get('thought'))
    rows=json.loads(raw)
    if not isinstance(rows,list) or any(r.get('uid') not in uids for r in rows):raise ValueError('Image transcription IDs differ')
    out.write_text(json.dumps({'model':data.get('modelVersion'),'uids':uids,'draft':rows,
                               'usage':data.get('usageMetadata'),'finish_reason':candidate.get('finishReason'),
                               'status':'initial_draft_requires_review'},ensure_ascii=False,indent=2),encoding='utf8')
    return {'uids':uids,'rows':len(rows),'finish':candidate.get('finishReason')}


def main():
    p=argparse.ArgumentParser();p.add_argument('uids',nargs='+',type=int);p.add_argument('--batch-size',type=int,default=2);p.add_argument('--workers',type=int,default=1)
    a=p.parse_args();(WORK/'api').mkdir(exist_ok=True)
    groups=[a.uids[i:i+a.batch_size] for i in range(0,len(a.uids),a.batch_size)]
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        for r in pool.map(batch,groups):print(json.dumps(r),flush=True)


if __name__=='__main__':main()
