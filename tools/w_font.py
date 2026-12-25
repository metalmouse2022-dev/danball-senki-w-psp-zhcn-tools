"""PSP W RMDT font textures: verified linear 4bpp, RGBA4444 CLUT.

This decoder intentionally accepts only the layout seen in the 16 recorded
font samples. Preserve duplicate palette indices and all container metadata.
"""
from pathlib import Path
import struct
import sys
import hashlib
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
INV = ROOT / 'work/investigation_20261116'
sys.path.insert(0, str(INV / 'references/wars'))
from rmd import Rmd, GLOBAL_CHARS, LOCAL_BASE, ruby_reading, encode_tokens


def need(value, message):
    if not value:
        raise ValueError(message)


class FontTexture:
    def __init__(self, data):
        need(len(data)>=0x250, 'truncated RMDT')
        for offset,magic in [(0,b' FIA'),(0x10,b'Xgmip'),(0x80,b'ttlp'),
                             (0x100,b' FMA'),(0x150,b'ffub'),(0x180,b'rdda')]:
            need(data[offset:offset+len(magic)]==magic, f'unsupported RMDT header at {offset:#x}')
        self.width,self.height=struct.unpack_from('<HH',data,0x38)
        need(self.width>0 and self.width%2==0 and self.height>0,'invalid font texture dimensions')
        size=self.width*self.height//2
        need(len(data)==0x250+size and struct.unpack_from('<I',data,0x160)[0]==size and
             struct.unpack_from('<I',data,0x1a0)[0]==size,'RMDT size fields disagree')
        need(struct.unpack_from('<H',data,0xb4)[0]==16,'not a 16-colour font palette')
        self.data=data
        words=np.frombuffer(data,'<u2',16,0xe0).astype(np.uint32)
        self.palette=np.stack([((words>>n)&15)*17 for n in (0,4,8,12)],axis=1).astype(np.uint8)
        packed=np.frombuffer(data,np.uint8,size,0x250).reshape(self.height,self.width//2)
        self.indices=np.empty((self.height,self.width),np.uint8)
        self.indices[:,::2]=packed&15
        self.indices[:,1::2]=packed>>4

    def encode(self, indices):
        need(indices.shape==self.indices.shape and indices.dtype==np.uint8 and
             int(indices.max())<16,'invalid palette index array')
        return self.data[:0x250]+(indices[:,::2]|(indices[:,1::2]<<4)).tobytes()

    def mask(self):
        need(all(np.array_equal(c[:3],[255,255,255]) for c in self.palette if c[3]),
             'font has non-white ink; alpha-only interpretation unsupported')
        return Image.fromarray(self.palette[self.indices,3])


def glyph_key(cell, bitmap):
    # Full SHA-256: no semantic guesses are admitted as verified mappings.
    return f'{cell}_{bitmap.width}x{bitmap.height}_'+hashlib.sha256(bitmap.tobytes()).hexdigest()


def glyphs(font, texture, *, global_count=297):
    need((font.atlas_w,font.atlas_h)==(texture.width,texture.height),'RMD/RMDT dimension mismatch')
    atlas=texture.mask()
    count=font.glyph_count if not font.msg_count else font.glyph_count-global_count
    result=[]
    for i in range(count):
        rect,advance=font.glyph_rect(i)
        x0,y0,x1,y1=rect
        need(0<=x0<x1<=atlas.width and 0<=y0<y1<=atlas.height, f'glyph {i} outside texture')
        bitmap=atlas.crop(rect)
        result.append({'index':i,'rect':rect,'advance':advance,'bitmap':bitmap,'key':glyph_key(font.cell,bitmap)})
    return result


def text_preview(font, offset, names):
    parts=[]
    for token in font.tokens(offset):
        if token[0]=='g':
            v=token[1]
            if 1<=v<=297:parts.append(GLOBAL_CHARS[v-1])
            elif v>=301:parts.append(names.get(v-301,f'{{G{v-301}}}'))
            else:raise ValueError(f'unknown glyph token {v}')
        else:
            _,cid,params=token
            if cid==16:parts.append('[ruby:'+ruby_reading(params)+']')
            elif cid==17:parts.append('[/ruby]')
            elif cid==0:parts.append('[n]')
            elif cid==6:parts.append('[p]')
            else:parts.append(f'[ctl{cid}:{params.hex()}]')
    return ''.join(parts)
