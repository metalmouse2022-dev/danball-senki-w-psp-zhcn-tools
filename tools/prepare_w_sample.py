"""Create a reviewed seed map and reuse 14 prior translations for a font probe."""
import json,hashlib,csv,re
from collections import Counter
from w_font import ROOT,FontTexture,Rmd,glyphs,text_preview,encode_tokens,need

BASE=ROOT/'work/font_probe_v001'
DATA=ROOT/'text'


def main():
    DATA.mkdir(exist_ok=True)
    seeds={
        'main_1000_89':{**dict(enumerate('斬明鏡止水大真空月華乱舞神速剣白虎衝波刃超旋風気功弾地獄苦撃零光一閃雷炎')),
                        **dict(enumerate('調入出移山野花咲海道灰原川村青島古城笠宇崎拓也郷田仙晶子口寺三影矢沢谷八英二北沙希細井',65))},
        'main_1000_99':{**dict(enumerate('超銀河煌剣炎神斬界刀霊')),
                        **dict(enumerate('雷真剛武妖黒帝馬轟王',15)),
                        **dict(enumerate('鋼鉄棍月迅星仙竜火紫皇覇君雛',48))}
    }
    records=[]
    for name,known in seeds.items():
        other=name.replace('_89','_91').replace('_99','_101')
        r=Rmd((BASE/(name+'.rmd')).read_bytes());small=Rmd((BASE/(other+'.rmd')).read_bytes())
        a=[(mid,encode_tokens(list(r.tokens(off)))) for mid,off,_,_ in r.messages()]
        b=[(mid,encode_tokens(list(small.tokens(off)))) for mid,off,_,_ in small.messages()]
        need(a==b and r.glyph_count==small.glyph_count,'14/10 local glyph IDs are not equivalent')
        for source,font in [(name,r),(other,small)]:
            gg=glyphs(font,FontTexture((BASE/(source+'.rmdt')).read_bytes()))
            for idx,ch in known.items():
                records.append({'key':gg[idx]['key'],'char':ch,'source':source,'index':idx,
                    'evidence':name+'_first108.png','method':'visual' if source==name else 'same-message-token-IDs-as-visual-14px',
                    'rmd_sha256':hashlib.sha256(font.data).hexdigest()})
    names={}
    for rec in records:
        need(rec['key'] not in names or names[rec['key']]==rec['char'],'glyph map collision')
        names[rec['key']]=rec['char']
    (DATA/'glyph_map_seed.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf8')
    mapped=[]
    for pair in json.loads((BASE/'pairs.json').read_text(encoding='utf8')):
        name=pair['name'];r=Rmd((BASE/(name+'.rmd')).read_bytes())
        if not r.msg_count:continue
        gg=glyphs(r,FontTexture((BASE/(name+'.rmdt')).read_bytes()))
        lookup={g['index']:names[g['key']] for g in gg if g['key'] in names}
        lines=[{'id':mid,'text':text_preview(r,off,lookup)} for mid,off,_,_ in r.messages()]
        (BASE/(name+'_mapped.json')).write_text(json.dumps(lines,ensure_ascii=False,indent=2),encoding='utf8')
        mapped.append({'name':name,'known_glyphs':len(lookup),'local_glyphs':len(gg),
                       'fully_readable_messages':sum('{G' not in x['text'] for x in lines),'messages':len(lines)})
    selections={'main_1000_89':{17172:'はい',17173:'いいえ',17175:'やめる',17274:'カスタマイズ',17404:'かう',17405:'うる',17502:'セーブする'},
                'main_1000_99':{5000:'ブロードソード',5001:'ナイルブレード',5002:'ファラオブレード',5003:'バスターソード',5004:'ムラマサ',5005:'グラディウス',5007:'超銀河ブレード'}}
    prior=ROOT.parent/'纸箱战机1加强版/text/full'
    unique=json.loads((prior/'unique.json').read_text(encoding='utf8'));tm={}
    for file in ['reviewed.json','reused.json']:
        for k,zh in json.loads((prior/file).read_text(encoding='utf8')).items():
            if k in unique:tm.setdefault(unique[k]['ja'],(zh,k,file))
    glossary={r['日文']:r['简中'] for r in csv.DictReader((prior/'glossary.tsv').open(encoding='utf8'),delimiter='\t')}
    targets=[]
    for source,chosen in selections.items():
        actual={row['id']:row['text'] for row in json.loads((BASE/(source+'_mapped.json')).read_text(encoding='utf8'))}
        for mid,ja in chosen.items():
            need(re.sub(r'\[ruby:[^]]*\]|\[/ruby\]','',actual[mid])==ja,'source reading does not match selection')
            if ja in glossary:zh=glossary[ja];provenance={'file':'glossary.tsv','key':ja}
            else:
                need(ja in tm,'no reusable translation')
                zh,key,file=tm[ja];provenance={'file':file,'key':key}
            targets.append({'source':source,'message_id':mid,'ja':ja,'zh':zh,'prior_translation':provenance,
                            'status':'reused-and-reviewed-for-offline-font-sample',
                            'sample_enabled':mid!=5005,
                            'note':'Deferred from the pilot: the complete 14-term set exceeds the small atlas packed-size limit by 77 bytes.' if mid==5005 else ''})
    (DATA/'sample_v001.json').write_text(json.dumps(targets,ensure_ascii=False,indent=2),encoding='utf8')
    (DATA/'glossary_sample.json').write_text(json.dumps({x['ja']:x['zh'] for x in targets},ensure_ascii=False,indent=2),encoding='utf8')
    report={'manual_seed_records':len(records),'unique_bitmap_keys':len(names),'mapped_samples':mapped,'translations':targets}
    (BASE/'mapping_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'seeds':len(records),'keys':len(names),'sample_terms':targets},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
