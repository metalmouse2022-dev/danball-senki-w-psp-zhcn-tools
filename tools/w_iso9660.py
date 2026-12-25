"""Strict read-only ISO9660 extent audit for the observed W disc layout.

Adapted from BOOST's relocation audit; no BOOST sector numbers or font format.
"""
from dataclasses import dataclass
import struct

SECTOR=2048

def need(condition,message):
    if not condition:raise ValueError(message)

def align(n):return (n+SECTOR-1)//SECTOR*SECTOR

def read_at(f,pos,size):
    f.seek(pos);data=f.read(size);need(len(data)==size,f'truncated read at {pos:#x}');return data

def dual(data,off):
    a=struct.unpack_from('<I',data,off)[0];b=struct.unpack_from('>I',data,off+4)[0]
    need(a==b,'ISO LE/BE fields disagree');return a

@dataclass(frozen=True)
class Record:
    data:bytes
    offset:int
    lba:int
    size:int
    @property
    def allocation(self):return (self.lba*SECTOR,self.lba*SECTOR+align(self.size))

def snapshot(f,image_size):
    pvd=read_at(f,16*SECTOR,SECTOR);term=read_at(f,17*SECTOR,SECTOR)
    need(pvd[:7]==b'\x01CD001\x01' and term[:7]==b'\xffCD001\x01','unsupported volume descriptor layout')
    need(dual(pvd,80)*SECTOR==image_size,'volume size differs')
    need(struct.unpack_from('<H',pvd,128)[0]==SECTOR and struct.unpack_from('>H',pvd,130)[0]==SECTOR,'sector size differs')
    ranges=[('system and volume descriptors',(0,18*SECTOR))];records={};visited=set()
    def add(name,start,end):
        need(0<=start<=end<=image_size,f'invalid extent {name}')
        if start<end:ranges.append((name,(start,end)))
    path_size=align(dual(pvd,132))
    for pos,order in ((140,'<'),(144,'<'),(148,'>'),(152,'>')):
        lba=struct.unpack_from(order+'I',pvd,pos)[0]
        if lba:add(f'path table {pos}',lba*SECTOR,lba*SECTOR+path_size)
    def record(data,pos):
        need(len(data)>=34 and data[0]==len(data) and 33+data[32]<=len(data),'invalid directory entry')
        need(not(data[1] or data[25]&0x80 or data[26] or data[27]),'unsupported ISO record layout')
        return Record(data,pos,dual(data,2),dual(data,10))
    def walk(parent,owner):
        start=owner.lba*SECTOR
        need(start not in visited and owner.size%SECTOR==0,'invalid/repeated directory')
        visited.add(start);listing=read_at(f,start,owner.size);pos=0
        while pos<len(listing):
            size=listing[pos];boundary=align(pos+1)
            if not size:
                need(not any(listing[pos:boundary]),'nonzero directory padding');pos=boundary;continue
            need(pos+size<=boundary,'directory record crosses sector')
            r=record(listing[pos:pos+size],start+pos);ident=r.data[33:33+r.data[32]];pos+=size
            relative=ident in (b'\0',b'\1')
            name=parent+'/'+('.' if ident==b'\0' else '..' if ident==b'\1' else ident.decode('ascii'))
            need(name not in records,'duplicate directory record');records[name]=r
            if not relative:
                add(name,*r.allocation)
                if r.data[25]&2:walk(name,r)
    root=record(pvd[156:156+pvd[156]],16*SECTOR+156)
    need(root.data[25]&2,'root is not a directory');add('/',*root.allocation);walk('',root)
    return records,ranges

def owners(ranges,interval):
    a,b=interval
    return [name for name,(start,end) in ranges if start<b and a<end]
