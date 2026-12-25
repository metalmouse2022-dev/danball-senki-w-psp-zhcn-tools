"""One small Google translation batch; credentials remain in the shared private file."""
from pathlib import Path
import json,re,urllib.request,urllib.error,sys

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'work/early_v002'
import os
CONFIG=Path(os.environ.get('GEMINI_API_CONFIG', 'config/google_api_key.txt'))
SERVICE='https://generativelanguage.googleapis.com/v1beta/'


class GoogleHTTPError(RuntimeError):
    def __init__(self, status, retry_after, error_body):
        super().__init__(f'Google HTTP {status}')
        self.status = status
        self.retry_after = retry_after
        self.retry_seconds = 0
        self.quota_ids = []
        try:
            details = json.loads(error_body).get('error', {}).get('details', [])
        except (UnicodeError, ValueError, AttributeError):
            return
        for item in details:
            if not isinstance(item, dict):
                continue
            if item.get('@type') == 'type.googleapis.com/google.rpc.RetryInfo':
                delay = re.fullmatch(r'(\d+)(\.\d+)?s', str(item.get('retryDelay', '')))
                if delay:
                    self.retry_seconds = max(self.retry_seconds, int(delay[1]) + bool(delay[2]))
            if item.get('@type') == 'type.googleapis.com/google.rpc.QuotaFailure':
                for rule in item.get('violations', []):
                    quota_id = rule.get('quotaId') if isinstance(rule, dict) else None
                    if isinstance(quota_id, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{2,180}', quota_id):
                        self.quota_ids.append(quota_id)


def request(path,payload=None,timeout=30):
    keys=re.findall(r'AIza[^\s\"\'<>]+',CONFIG.read_text(encoding='utf-8-sig'))
    if len(keys)!=1:raise ValueError('Expected exactly one configured Google credential')
    req=urllib.request.Request(SERVICE+path,data=json.dumps(payload,ensure_ascii=False).encode('utf8') if payload else None,
                               headers={'x-goog-api-key':keys[0],'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=timeout) as response:return json.load(response)
    except urllib.error.HTTPError as exc:
        raise GoogleHTTPError(exc.code, exc.headers.get('Retry-After'), exc.read(65536)) from None
    except urllib.error.URLError:
        raise RuntimeError('Google network connection unavailable') from None


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    if sys.argv[1]=='models':
        data=request('models?pageSize=1000')
        models=[m['name'] for m in data.get('models',[]) if 'generateContent' in m.get('supportedGenerationMethods',[])]
        (OUT/'api_models.json').write_text(json.dumps(models,indent=2),encoding='utf8')
        print(json.dumps([m for m in models if 'flash' in m],indent=2));return
    model=sys.argv[2]
    models=json.loads((OUT/'api_models.json').read_text(encoding='utf8'))
    if model not in models:raise ValueError('Model was not returned by the service')
    rows=[{'id':'npc','ja':'当店はＬＢＸバトルの\nジオラマ以外にも格闘ゲームなども\n充実してますよ。'},
          {'id':'speaker','ja':'店員'}, {'id':'new','ja':'はじめから'}, {'id':'continue','ja':'つづきから'},
          {'id':'download','ja':'ダウンロード'},{'id':'install','ja':'データインストール'},
          {'id':'name_confirm','ja':'このプレイヤー名でよろしいですか？\n一度決めると変更することは出来ません。'}]
    prompt='你是PSP《纸箱战机W》简体中文本地化初译员。仅输出JSON数组，每项id和zh，不增加id。保留英文LBX，店员自然亲切；ジオラマ指LBX对战用场景模型。npc译文恰好3行，每行不超过20个全角字宽；name_confirm恰好2行，每行不超过22个全角字宽。标题菜单每条不超过5个汉字，不含换行。其余不加控制符。待译条目：'+json.dumps(rows,ensure_ascii=False)
    payload={'contents':[{'role':'user','parts':[{'text':prompt}]}],
             'generationConfig':{'temperature':0.2,'responseMimeType':'application/json'}}
    data=request(model+':generateContent',payload)
    raw=''.join(p.get('text','') for p in data.get('candidates',[{}])[0].get('content',{}).get('parts',[]) if not p.get('thought'))
    values=json.loads(raw)
    if not isinstance(values,list) or len(values)!=len(rows) or len({r.get('id') for r in values})!=len(rows) or {r.get('id') for r in values}!={r['id'] for r in rows}:raise ValueError('Translation IDs differ')
    if any(not isinstance(r.get('zh'),str) or not r['zh'] for r in values):raise ValueError('Invalid translation value')
    report={'service':'Google native Gemini','config_path':str(CONFIG),'model':model,'input':rows,'draft':values,
            'usage':data.get('usageMetadata'),'status':'initial-draft-needs-local-review'}
    (OUT/'api_translation_draft.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'model':model,'draft':values,'usage':data.get('usageMetadata')},ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:main()
    except Exception as exc:print(type(exc).__name__+': '+str(exc));sys.exit(1)
