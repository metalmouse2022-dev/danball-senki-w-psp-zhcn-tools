"""Bounded PSP W AIF/AMF image reader and lossless index-plane writer.

PSP swizzle is 16-byte by 8-row tiles, consistent with PPSSPP's
GPU/Common/TextureDecoder.cpp DoUnswizzleTex16 (v1.19.3).
"""
import struct
import numpy as np
from PIL import Image
from w_font import need


def colors(data, fmt):
    fmt &= 0x3ff
    if fmt == 8:
        return np.frombuffer(data,np.uint8).reshape(-1,4).copy()
    v = np.frombuffer(data,'<u2').astype(np.uint32)
    if fmt == 6:
        return np.stack([((v>>n)&15)*17 for n in (0,4,8,12)],1).astype(np.uint8)
    if fmt == 5:
        rgb=[((v>>n)&31)*255//31 for n in (0,5,10)]
        return np.stack(rgb+[(v>>15)*255],1).astype(np.uint8)
    if fmt in (3,4):
        return np.stack([(v&31)*255//31,((v>>5)&63)*255//63,((v>>11)&31)*255//31,
                         np.full(len(v),255,np.uint32)],1).astype(np.uint8)
    raise ValueError(f'unsupported AIF color format {fmt:#x}')


class Aif:
    def __init__(self,raw):
        self.raw=raw
        need(raw[:4]==b' FIA' and raw[16:20]==b'Xgmi','unsupported image header')
        self.format=struct.unpack_from('<I',raw,0x30)[0]
        self.width,self.height,self.depth,self.bpp=struct.unpack_from('<4H',raw,0x38)
        self.pitch,self.size=struct.unpack_from('<II',raw,0x48)
        self.swizzle=bool(self.format&0x10000)
        need(self.depth==1 and self.width>0 and self.height>0,'unsupported image dimensions')
        need(self.pitch*self.height==self.size,'unsupported mip/stride size')
        fma=struct.unpack_from('<I',raw,12)[0]
        need(raw[fma:fma+4]==b' FMA' and raw[fma+0x50:fma+0x54]==b'ffub','unsupported AMF layout')
        buff=fma+0x50
        self.pixel_start=buff+struct.unpack_from('<I',raw,buff+0x18)[0]
        need(self.pixel_start+self.size<=len(raw),'pixel buffer exceeds resource')
        native=np.frombuffer(raw,np.uint8,self.size,self.pixel_start)
        if self.swizzle:
            need(self.pitch%16==0 and self.height%8==0,'unsupported swizzle edge')
            linear=native.reshape(self.height//8,self.pitch//16,8,16).transpose(0,2,1,3).reshape(self.height,self.pitch)
        else:
            linear=native.reshape(self.height,self.pitch)
        self.linear=linear.copy()
        self.palette=None
        self.indices=None
        if self.bpp in (4,8):
            pltt=16+struct.unpack_from('<I',raw,28)[0]
            need(raw[pltt:pltt+4]==b'ttlp','missing palette')
            fmt,count=struct.unpack_from('<II',raw,pltt+0x30)
            offset=pltt+struct.unpack_from('<I',raw,pltt+0x14)[0]
            stride=4 if fmt&0x3ff==8 else 2
            need(count in (16,256) and offset+count*stride<=fma,'palette outside FIA')
            self.palette=colors(raw[offset:offset+count*stride],fmt)
            if self.bpp==8:
                self.indices=linear[:,:self.width].copy()
            else:
                packed=linear[:,:self.width//2]
                self.indices=np.empty((self.height,self.width),np.uint8)
                self.indices[:,::2]=packed&15
                self.indices[:,1::2]=packed>>4
            self.rgba=self.palette[self.indices]
        else:
            need(self.bpp in (16,32),'unsupported direct pixel size')
            self.rgba=colors(linear[:,:self.width*self.bpp//8].tobytes(),self.format).reshape(self.height,self.width,4)

    def image(self):
        return Image.fromarray(self.rgba)

    def encode_indices(self,indices):
        need(self.indices is not None and indices.shape==self.indices.shape,'wrong indexed canvas')
        need(int(indices.max())<len(self.palette),'palette index exceeds palette')
        linear=self.linear.copy()
        if self.bpp==8:
            linear[:,:self.width]=indices
        else:
            linear[:,:self.width//2]=indices[:,::2]|(indices[:,1::2]<<4)
        return self._encode_linear(linear)

    def _encode_linear(self,linear):
        if self.swizzle:
            native=linear.reshape(self.height//8,8,self.pitch//16,16).transpose(0,2,1,3).tobytes()
        else:
            native=linear.tobytes()
        need(len(native)==self.size,'encoded pixel size changed')
        return self.raw[:self.pixel_start]+native+self.raw[self.pixel_start+self.size:]

    def encode_rgba32(self,rgba):
        need(self.bpp==32 and self.format&0x3ff==8 and rgba.shape==self.rgba.shape,'not direct RGBA8888')
        linear=self.linear.copy()
        linear[:,:self.width*4]=rgba.reshape(self.height,self.width*4)
        return self._encode_linear(linear)
