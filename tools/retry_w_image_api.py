"""Task-local five-minute Hydrogen retry; stops on success or the task stop marker."""
from pathlib import Path
import json
import time
from api_v002 import request
from w_font import ROOT

WORK=ROOT/'work/images_v007'
STOP=WORK/'api_retry_r1.stop'
ROWS=['ソルビアンカチーム','サイモン・パガーニ','シャンビークス','チームアラシ',
      'カイル＆アメト','ロイドブラザーズ','ミゼルトラウザーとビル','これまでのダイジェスト']


def main():
    log=WORK/'api/retry_remaining_names.json'
    history=[]
    for attempt in range(12):
        if STOP.exists():break
        now=time.time();record={'time':now,'model':'models/gemini-4-hydrogen','attempt':attempt+1}
        requests=WORK/'api_attempts.json'
        journal=json.loads(requests.read_text('utf8'))
        day=time.strftime('%Y-%m-%d')
        used=sum(time.strftime('%Y-%m-%d',time.localtime(r['time']))==day for r in journal)
        if used>=500:break
        journal.append({**record,'input':ROWS,'status':'requested'})
        requests.write_text(json.dumps(journal,ensure_ascii=False,indent=2),encoding='utf8')
        try:
            payload={'contents':[{'role':'user','parts':[{'text':'纸箱战机W图片汉化，简体中文初译这些队伍名和开发占位说明。保持英文不译，仅返回JSON对象。'+json.dumps(ROWS,ensure_ascii=False)}]}],
                     'generationConfig':{'temperature':0.1,'responseMimeType':'application/json','maxOutputTokens':1200,
                                         'thinkingConfig':{'thinkingLevel':'low'}}}
            data=request('models/gemini-4-hydrogen:generateContent',payload,timeout=35)
            candidate=data['candidates'][0]
            raw=''.join(p.get('text','') for p in candidate.get('content',{}).get('parts',[]) if not p.get('thought'))
            record.update(ok=True,draft=json.loads(raw),usage=data.get('usageMetadata'))
        except Exception as error:
            record.update(ok=False,error=type(error).__name__,status=getattr(error,'status',None),quota_ids=getattr(error,'quota_ids',[]))
        history.append(record);log.write_text(json.dumps(history,ensure_ascii=False,indent=2),encoding='utf8')
        print(json.dumps({k:v for k,v in record.items() if k not in ('draft','usage')}),flush=True)
        if record['ok']:break
        deadline=now+300
        while time.time()<deadline and not STOP.exists():time.sleep(min(5,max(.1,deadline-time.time())))


if __name__=='__main__':main()
