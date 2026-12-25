"""Apply the Vita title artwork and signed introduction to the existing r03 ZIP."""
import copy
import hashlib
import json
import shutil
import struct
import subprocess
import zipfile
from io import BytesIO
from pathlib import Path

from PIL import Image
from build_w_psp_fixed_lba import open_arc
from build_w_psp_r01 import MAIN, ROOT, dual, copy_region, region_hash
from build_w_vita_boot_probe import blocks
from build_w_vita_ins_align import collect
from extract_w_text import open_loose_archive
from inventory_w_whiteblocks import decode, entries, payload, seek_starts
from render_w_image_edits import apply, word
from w_iso9660 import need, snapshot, read_at, owners, align, SECTOR

WORK = ROOT / 'work/dlc_202/art_r04'
BUILD = ROOT / 'build'
IMAGES = ROOT / 'work/images_v007'
SYSTEM = IMAGES / 'system'
PGD = ROOT / 'work/dlc_202/work_refs/w_dlc_read_pgd.exe'
SOURCE = ROOT / '【AI汉化】PSP Level5《纸箱战机W》/米泽尔篇DLC汉化.zip'
TARGET = BUILD / '米泽尔篇DLC汉化_r04.zip'
sha = lambda b: hashlib.sha256(b).hexdigest()


def checksum(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def artwork():
    intro = Image.open(SYSTEM / 'edited_PSP_GAME_PIC0.PNG').convert('RGBA')
    mark = word('metalmouse汉化', 12, pixel=True, shadow=1)
    x, y = 295 - mark.width, 159 - mark.height
    need(intro.getchannel('A').crop((x, y, x+mark.width, y+mark.height)).getextrema() == (0, 0),
         'credit overlaps existing text')
    intro.alpha_composite(mark, (x, y))
    intro.save(WORK / 'PIC0_credit.png', optimize=True, compress_level=9)
    before = (WORK / 'NPJH50618UNLOCKDATA_ICON0.PNG').read_bytes()
    recipe = json.loads((IMAGES / 'edits.json').read_text('utf8'))['images']
    edits = copy.deepcopy(next(r['edits'] for r in recipe if r['uid'] == 18))
    edits[-1]['zh'] = '解锁数据'
    unlock, _, _ = apply(before, edits)
    (WORK / 'ICON0_unlock.png').write_bytes(unlock)
    with (BUILD / 'W_D_INS_ALIGN.iso').open('rb') as f:
        files, _ = snapshot(f, (BUILD / 'W_D_INS_ALIGN.iso').stat().st_size)
        data = open_arc(f, MAIN, files[MAIN]).extract('1100')
        return {i: payload(data, entries(data)[i]) for i in (2, 8)}, unlock


def write_edat(plain, template, title, unlock):
    edits = []
    targets = []
    alignments = []
    with plain.open('rb') as f:
        a = open_loose_archive(f, plain)
        limits = {}
        if '59004' in a.members:
            parent = a.extract('13010')
            ix = entries(payload(parent, entries(parent)[12]))
            limits = {('59004', e[3]): e[2] for e in ix if e[0] == b'-FIR'}
        for key, row in a.members.items():
            pos = row['offset']
            if row['ascii'].startswith('MRON3.00'):
                collect(a.extract(key), key, pos, alignments, row['stored_size'])
            elif row['ascii'].startswith('SeekFile'):
                data = a.extract(key)
                starts = seek_starts(data)
                for start, end in zip(starts, starts[1:] + [len(data)]):
                    collect(data[start:end], f'{key}/s{start // SECTOR}', pos+start, alignments,
                            limits.get((key, start), end-start))
        for pos, new, name in alignments:
            parts = name.split('/')
            if parts[1].startswith('s'):
                need((parts[0], int(parts[1][1:])*SECTOR) in limits, 'missing DLC RIF read length')
            edits.append((pos, new))
        for member, i in [('1100', 2), ('1100', 8), ('1304', 0)]:
            if member not in a.members:
                continue
            data = a.extract(member)
            es = entries(data)
            entry = es[i]
            pos = a.members[member]['offset']
            old = payload(data, entry)
            need(entry[0] == b'GAMI' and sum(v[3] == entry[3] for v in es) == 1
                 and entry[3] + len(old) <= min((v[3] for v in es if v[3] > entry[3]), default=len(data)),
                 'art slot overlaps another entry')
            if member == '1100':
                jp = (IMAGES / 'raw' / ('0003.bin' if i == 2 else '0009.bin')).read_bytes()
                need(decode(old) == jp, 'DLC title source differs')
                new = title[i]
                need(new[:8] == old[:8] and new[12:32] == old[12:32] and
                     all(p % 2 == 0 for p, *_ in blocks(new)), 'title SLZ header differs')
            else:
                need(old[:4] == b'SLZ\0' and decode(old) == (WORK/'NPJH50618UNLOCKDATA_ICON0.PNG').read_bytes(),
                     'unexpected unlock icon')
                header = bytearray(old[:32])
                struct.pack_into('<II', header, 8, len(unlock), len(unlock))
                new = bytes(header) + unlock
                edits.append((pos + 32 + i*32 + 8, struct.pack('<I', len(unlock))))
            need(len(new) <= len(old), 'art exceeds original packed slot')
            edits.append((pos + entry[3], new.ljust(len(old), b'\0')))
            targets.append((member, i, sha(decode(new)), len(old), len(new)))
        edited = WORK / (plain.stem + '.r04.cpk')
        n = plain.stat().st_size
        with edited.open('xb') as out:
            end = 0
            for pos, patch in sorted(edits):
                need(end <= pos and pos+len(patch) <= n, 'overlapping/out-of-bounds patch')
                copy_region(f,out,end,pos-end)
                out.write(patch)
                end = pos + len(patch)
            copy_region(f,out,end,n-end)
    out = WORK / ('r04_' + template.name)
    subprocess.run([PGD, '--pack', template, edited, out], check=True)
    back = WORK / (plain.stem+'.readback')
    subprocess.run([PGD, '--verify', out, back], check=True)
    need(checksum(edited) == checksum(back) and out.stat().st_size == template.stat().st_size, 'EDAT roundtrip differs')
    with back.open('rb') as f, plain.open('rb') as original:
        end = 0
        for pos, patch in sorted(edits):
            need(region_hash(f, end, pos-end) == region_hash(original, end, pos-end) and
                 read_at(f,pos,len(patch)) == patch, 'unexpected CPK changes')
            end = pos+len(patch)
        need(region_hash(f,end,n-end)==region_hash(original,end,n-end), 'unexpected tail')
        a = open_loose_archive(f, back)
        for key, i, expected, *_ in targets:
            data = a.extract(key)
            need(sha(decode(payload(data, entries(data)[i]))) == expected, 'DLC art readback differs')
    back.unlink()
    edited.unlink()
    return out, dict(pictures=targets, aligned_streams=len(alignments))


def patch_full_intro(intro):
    source = BUILD/'W_VITA_FULL.iso'
    target = BUILD/'W_VITA_FULL_CREDIT.iso'
    partial = target.with_suffix('.iso.partial')
    need(not target.exists(), 'signed ISO already exists')
    size = source.stat().st_size
    path = '/PSP_GAME/PIC0.PNG'
    original = (SYSTEM/'PSP_GAME_PIC0.PNG').read_bytes()
    with source.open('rb') as src:
        need(hashlib.file_digest(src,'sha256').hexdigest() == '7b72a79c91b188ff63d1c7fa140f9b9e45b4ddd5118996ef8a7dc7b1ef9aa033',
             'full Vita base differs')
        files, ranges = snapshot(src,size)
        rec = files[path]
        pos = rec.lba*SECTOR
        need(read_at(src,pos,rec.size) == (SYSTEM/'edited_PSP_GAME_PIC0.PNG').read_bytes() and
             len(intro) <= len(original) and owners(ranges,(pos,pos+align(len(intro)))) == [path],
             'invalid intro slot')
        changes = [(rec.offset+10,dual(len(intro))), (pos,intro)]
        with partial.open('xb') as out:
            end = 0
            for at, patch in changes:
                copy_region(src,out,end,at-end)
                out.write(patch)
                end = at+len(patch)
            copy_region(src,out,end,size-end)
        with partial.open('rb') as dst:
            output,_ = snapshot(dst,partial.stat().st_size)
            need(output[path].size==len(intro) and read_at(dst,output[path].lba*SECTOR,len(intro))==intro,'ISO PIC0 differs')
            end=0
            for at, patch in changes+[(size,b'')]:
                need(region_hash(src,end,at-end)==region_hash(dst,end,at-end),'ISO bytes outside PIC0 differ')
                end=at+len(patch)
    partial.rename(target)
    return checksum(target)


def main():
    WORK.mkdir(exist_ok=True, parents=True)
    need(not TARGET.exists(), 'r04 ZIP already exists')
    tool = ROOT / 'work/dlc_202/ppsspp_20261119/check.json'
    known = json.loads(tool.read_text('utf8'))['game_files_sha256']
    report = {}
    replacements = {}
    with zipfile.ZipFile(SOURCE) as zin:
        files = zin.infolist()
        def named(suffix):
            item, = [r for r in files if r.filename.endswith('/'+suffix)]
            return item.filename
        def stage(suffix):
            dest = WORK/suffix.replace('/','_')
            if not dest.exists():
                with zin.open(named(suffix)) as src,dest.open('xb') as out:
                    shutil.copyfileobj(src,out,1<<20)
            return dest
        for folder in ('NPJH50618UNLOCKDATA','NPJH50618DLCDATA'):
            need(stage(folder+'/ICON0.PNG').read_bytes()==zin.read(named(folder+'/ICON0.PNG')), 'savedata icon differs')
        title, unlock = artwork()
        intro = (WORK/'PIC0_credit.png').read_bytes()
        pbp = stage('PBOOT.PBP').read_bytes()
        need(sha(pbp)==known['GAME\\NPJH50618\\PBOOT.PBP'], 'PBOOT source differs')
        offs = struct.unpack_from('<8I',pbp,8)+(len(pbp),)
        new = bytearray(pbp)
        for i, old_path, data in [(1,'ICON0',(SYSTEM/'edited_PSP_GAME_ICON0.PNG').read_bytes()),(3,'PIC0',intro)]:
            start,end = offs[i:i+2]
            old = (SYSTEM/f'PSP_GAME_{old_path}.PNG').read_bytes()
            need(pbp[start:end] == old and len(data)<=len(old), 'PBOOT PNG source/size differs')
            new[start:end]=data.ljust(end-start,b'\0')
            with Image.open(BytesIO(new[start:end])) as im: im.verify()
        need(pbp[offs[4]:]==new[offs[4]:] and pbp[:offs[1]]==new[:offs[1]], 'PBOOT program or metadata differs')
        replacements[named('PBOOT.PBP')] = bytes(new)
        for stem in ('ex01','ex02'):
            filename=f'DA2File_psp_{stem}.EDAT'
            edat=stage(filename)
            need(checksum(edat)==known['GAME\\NPJH50618\\'+filename], 'EDAT source differs')
            plain=WORK/(stem+'.cpk')
            if not plain.exists():subprocess.run([PGD,'--verify',edat,plain],check=True)
            out, report[stem]=write_edat(plain,edat,title,unlock)
            replacements[named(filename)]=out
        for folder,icon in [('NPJH50618DLCDATA',(SYSTEM/'edited_PSP_GAME_USRDIR_ICON_ICON_TSS.PNG').read_bytes()),
                            ('NPJH50618UNLOCKDATA',unlock)]:
            original = zin.read(named(folder+'/ICON0.PNG'))
            sfo=zin.read(named(folder+'/PARAM.SFO'))
            need(len(icon)<=len(original),'icon exceeds slot')
            keys,values,count=struct.unpack_from('<III',sfo,8)
            params={}
            for i in range(count):
                key,_,length,_,offset=struct.unpack_from('<HHIII',sfo,20+16*i)
                params[sfo[keys+key:].split(b'\0',1)[0]]=sfo[values+offset:values+offset+length]
            listed=params[b'SAVEDATA_FILE_LIST']
            need(listed.startswith(b'SAVEDATA.BIN\0') and b'ICON0' not in listed,'icon is listed in secure save data')
            for info in files:
                if '/'+folder+'/ICON0' in info.filename and info.filename.endswith('.PNG'):
                    need(zin.read(info)==original,'unexpected alternative save icon')
                    replacements[info.filename]=icon
        partial=TARGET.with_suffix('.zip.partial')
        expected={}
        with zipfile.ZipFile(partial,'x') as zout:
            for entry in files:
                name=entry.filename
                if name in replacements:
                    replacement=replacements[name]
                    data=replacement.read_bytes() if isinstance(replacement,Path) else replacement
                else:
                    data=zin.read(entry)
                expected[name]=sha(data)
                need(len(data)<=entry.file_size,'ZIP member grew')
                zout.writestr(copy.copy(entry),data)
        with zipfile.ZipFile(partial) as z:
            need(z.namelist()==zin.namelist(), 'ZIP file list differs')
            for name, digest in expected.items():
                with z.open(name) as f: need(hashlib.file_digest(f,'sha256').hexdigest()==digest,'ZIP readback differs')
        partial.rename(TARGET)
    report.update(zip_sha256=checksum(TARGET), updated=sorted(replacements), signed_iso_sha256=patch_full_intro(intro),
                  savedata_payloads_unchanged=True, offline_verified=True, vita_test='pending')
    (BUILD/'DLC_r04_graphics.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n','utf8')
    print(json.dumps({k:report[k] for k in ('ex01','ex02','zip_sha256','signed_iso_sha256')},indent=2))


if __name__ == '__main__':
    main()
