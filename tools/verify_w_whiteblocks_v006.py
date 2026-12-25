"""Read final ISO samples with both SLZ readers and audit all repaired RIF lengths."""
import json
import struct
from contextlib import ExitStack

from inventory_w_whiteblocks import ROOT, WORK, BASE, Archive, entries, payload, decode, seek_starts
from build_w_whiteblock_probe import sha
from w_iso9660 import snapshot
from w_font import Rmd, FontTexture, need
from probe_slz import decode_slz


def main():
    report = json.loads((ROOT/'build/NPJH50618_zhCN_full_v006.json').read_text('utf8'))
    targets = {r['source']:r for r in report['resources']}
    selected = ['ins/6580/5','ins/6580/6']
    for prefix in ('ins/1107/', 'ins/1109/', 'ins/1002/', 'ins/12480/', 'ins/49143/',
                   'ins/53395/', 'ins/6815/'):
        matches = sorted(k for k in targets if k.startswith(prefix))
        if matches:
            selected.append(matches[0])
            if prefix in ('ins/1107/','ins/1109/'):
                selected.append(matches[-1])
    keys = sorted(targets)
    for i in range(16):
        key = keys[i*(len(keys)-1)//15]
        if key not in selected:
            selected.append(key)
        if len(selected) == 16:
            break
    results = []
    with ExitStack() as stack:
        archives = {}
        cache = {}
        for name,path in [('base',BASE),('v006',ROOT/'build/NPJH50618_zhCN_full_v006.iso')]:
            f = stack.enter_context(path.open('rb'))
            files,_ = snapshot(f,path.stat().st_size)
            for p,r in files.items():
                if p.endswith('.cpk'):
                    archives[name,'ins' if '_ins.cpk' in p else 'main'] = Archive(f,dict(path=p,lba=r.lba,size=r.size))
        def container(version,source):
            kind,member,*parts = source.split('/')
            key = version,kind,member
            if key not in cache:
                cache[key] = archives[version,kind].extract(member)
            data = cache[key]
            for part in parts:
                if part.startswith('s'):
                    start = int(part[1:])*2048
                    starts = seek_starts(data)
                    need(start in starts,'missing SeekFile segment')
                    n = starts.index(start)
                    end = starts[n+1] if n+1<len(starts) else len(data)
                    data = data[start:end]
                else:
                    data = decode(payload(data,entries(data)[int(part)]))
            return data
        for source in selected:
            parent,index = source.rsplit('/',1)
            index = int(index)
            pair = {}
            for version in ('base','v006'):
                data = container(version,parent)
                es = entries(data)
                packed = payload(data,es[index])
                raw = decode(packed)
                need(decode_slz(packed)[0] == raw,'independent RMD decode mismatch')
                j = next(i for i,e in enumerate(es) if e[:2] == (b'TDMR',es[index][1]))
                tp = payload(data,es[j])
                texture = decode(tp)
                need(decode_slz(tp)[0] == texture,'independent texture decode mismatch')
                pair[version] = raw,texture,tp
            before,old_image,_ = pair['base']
            after,image,packed = pair['v006']
            need(after[:0x78] == before[:0x78] and after[0x7c:] == before[0x7c:], 'glyph/text/metric difference')
            need(struct.unpack_from('<I',after,0x78)[0] == 1,'wrong texture count')
            need(image[0x250:] == old_image[0x250:] and image[0xe0:0x100] == old_image[0xe0:0x100],
                 'pixels or palette changed')
            key = tuple(targets[source]['new_key'])
            need(struct.unpack_from('<II',image,0x20) == struct.unpack_from('<II',image,0xa8) == key,
                 'image/palette keys differ')
            need(key[0]&127 == 0 and packed[24]&1 == 1 and struct.unpack_from('<H',packed,26)[0] == 16,
                 'loading metadata invalid')
            need(sha(after) == targets[source]['rmd_sha256'] and sha(image) == targets[source]['texture_sha256'],
                 'report hash differs')
            fr,im = Rmd(after),FontTexture(image)
            results.append({'source':source,'cell':fr.cell,'atlas':[im.width,im.height],
                            'added_texture':targets[source]['added_texture'],'passed':True})
        for row in report['seek_lengths']:
            data = container('v006',row['source'])
            e = entries(data)[row['index']]
            need(e[2] == row['after'] and e[3] == row['offset'],'RIF record readback differs')
            segment = container('v006',row['segment'])
            es = entries(segment)
            end = max([32+32*len(es)]+[x[3]+len(payload(segment,x)) for x in es])
            need(end <= e[2] <= row['span'],'RIF length does not cover actual payload')
        # The accepted scene's whole member must remain byte-identical to r01.
        need(container('v006','ins/6580') == (ROOT/'experiments/whiteblock_r01/ins_6580.mron').read_bytes(),
             'accepted r01 member changed')
    result = {'sampled_fonts':len(results),'samples':results,
              'seek_lengths_checked':len(report['seek_lengths']), 'accepted_scene_identical':True,
              'independent_slz_readback':True, 'offline_passed':True, 'runtime_verified':False}
    (WORK/'final_readback.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k!='samples'},ensure_ascii=False))


if __name__ == '__main__':
    main()
