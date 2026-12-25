"""Size-oriented native SLZ type 2 encoder.

Format reference: CUE/QuickBMS slz_triace and the pinned Wars slz.py reader.
Dynamic programming includes flag-byte cost, all legal LZ/RLE lengths and
all 4095-byte-window matches. It never changes the stream's compression type.
"""
import struct
import numpy as np
from numba import njit
from w_font import need


@njit(cache=True)
def block_encode(src):
    n=len(src)
    previous=np.full(n,-1,np.int32);heads=np.full(65536,-1,np.int32)
    match_len=np.zeros(n,np.int32);distance=np.zeros(n,np.int32)
    run=np.ones(n,np.int32)
    for i in range(n-2,-1,-1):
        if src[i]==src[i+1]:run[i]=min(274,run[i+1]+1)
    for i in range(n-2):
        h=(int(src[i])*251+int(src[i+1])*31+int(src[i+2]))&65535
        candidate=heads[h];previous[i]=candidate;heads[h]=i
        best=2;dist=0;limit=min(17,n-i)
        while candidate>=0 and i-candidate<=4095:
            if src[candidate]==src[i] and src[candidate+1]==src[i+1] and src[candidate+2]==src[i+2]:
                length=3
                while length<limit and src[candidate+length]==src[i+length]:length+=1
                if length>best:best=length;dist=i-candidate
                if best==limit:break
            candidate=previous[candidate]
        if best>=3:match_len[i]=best;distance[i]=dist
    cost=np.zeros((n+1,8),np.int32)
    lengths=np.ones((n,8),np.uint16);kinds=np.zeros((n,8),np.uint8)
    for i in range(n-1,-1,-1):
        for bit in range(8):
            nxt=(bit+1)&7;overhead=1 if bit==0 else 0
            best=1+cost[i+1,nxt];size=1;kind=0
            for length in range(3,match_len[i]+1):
                value=2+cost[i+length,nxt]
                if value<best:best=value;size=length;kind=1
            for length in range(4,min(run[i],18)+1):
                value=2+cost[i+length,nxt]
                if value<best:best=value;size=length;kind=2
            for length in range(19,run[i]+1):
                value=3+cost[i+length,nxt]
                if value<best:best=value;size=length;kind=2
            cost[i,bit]=best+overhead;lengths[i,bit]=size;kinds[i,bit]=kind
    out=np.empty(n*2+32,np.uint8);pos=0;i=0;bit=0;flag=0
    while i<n:
        if bit==0:flag=pos;out[pos]=0;pos+=1
        length=int(lengths[i,bit]);kind=kinds[i,bit]
        if kind==0:
            out[flag]|=1<<bit;out[pos]=src[i];pos+=1
        elif kind==1:
            dist=distance[i];out[pos]=dist&255;out[pos+1]=((length-3)<<4)|(dist>>8);pos+=2
        elif length<=18:
            out[pos]=src[i];out[pos+1]=0xf0|(length-3);pos+=2
        else:
            out[pos]=length-19;out[pos+1]=0xf0;out[pos+2]=src[i];pos+=3
        i+=length;bit=(bit+1)&7
    assert pos==cost[0,0]
    return out[:pos]


def compress(data,template):
    need(template[:4]==b'SLZ\x02' and len(template)==32,'requires an original type 2 header')
    need(struct.unpack_from('<II',template,16)==(0,32),'chained/unusual SLZ not supported by writer')
    payload=bytearray()
    for start in range(0,len(data),65536):
        chunk=data[start:start+65536]
        packed=block_encode(np.frombuffer(chunk,np.uint8)).tobytes()
        payload+=struct.pack('<H',len(packed))+packed if len(packed)<=65535 else b'\0\0'+chunk
    header=bytearray(template);struct.pack_into('<II',header,8,len(payload),len(data))
    return bytes(header)+payload
