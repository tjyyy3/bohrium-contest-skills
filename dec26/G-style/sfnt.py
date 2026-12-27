"""Small read-only TrueType metrics fallback for machines without fontTools.

Only common Unicode cmap formats and glyf bounding boxes. Use the full
fontTools path for CFF, variable instances and outline rendering.
"""
from bisect import bisect_left
from struct import unpack_from


class TrueType:
    def __init__(self,path,index):
        self.raw = path.read_bytes()
        offset = self.uint(12+4*index) if self.raw[:4]==b"ttcf" else 0
        self.tables = {}
        for i in range(self.word(offset+4)):
            tag,checksum,pos,size = unpack_from(">4sIII",self.raw,offset+12+16*i)
            self.tables[tag] = pos
        self.names = set()
        name = self.tables[b"name"]
        start = name+self.word(name+4)
        for i in range(self.word(name+2)):
            platform,enc,lang,key,n,p = unpack_from(">6H",self.raw,name+6+12*i)
            if platform in (0,3) and key in (1,4,16):
                self.names.add(self.raw[start+p:start+p+n].decode("utf-16-be",errors="replace"))
        if not self.supported:
            return
        self.units = self.word(self.tables[b"head"]+18)
        self.long = bool(self.word(self.tables[b"head"]+50))
        self.count = self.word(self.tables[b"hhea"]+34)
        table = self.tables[b"cmap"]
        self.maps = []
        for i in range(self.word(table+2)):
            pid,enc,pos = unpack_from(">HHI",self.raw,table+4+8*i)
            pos += table
            kind = self.word(pos)
            if not (pid==0 or (pid==3 and enc in (1,10))):
                continue
            if kind==12:
                ends = [self.uint(pos+20+12*j) for j in range(self.uint(pos+12))]
                self.maps.insert(0,(kind,pos,ends))
            if kind==4:
                ends = list(unpack_from(">"+str(self.word(pos+6)//2)+"H",self.raw,pos+14))
                self.maps.append((kind,pos,ends))

    @property
    def supported(self):
        return {b"glyf",b"loca",b"hmtx",b"cmap",b"head",b"hhea"} <= self.tables.keys()

    def word(self,pos):
        return unpack_from(">H",self.raw,pos)[0]

    def uint(self,pos):
        return unpack_from(">I",self.raw,pos)[0]

    def get(self,code):
        for kind,pos,ends in self.maps:
            idx = bisect_left(ends,code)
            if idx==len(ends):
                continue
            if kind==12:
                row = pos+16+12*idx
                start = self.uint(row)
                if code>=start:
                    return self.uint(row+8)+code-start
            else:
                span = 2*len(ends)
                row = pos+16+span+2*idx
                start = self.word(row)
                if code<start:
                    continue
                delta = self.word(row+span)
                addr = row+span*2
                step = self.word(addr)
                glyph = self.word(addr+step+2*(code-start)) if step else code
                if glyph:
                    return (glyph+delta)&65535
        return 0

    def advance(self,glyph):
        return self.word(self.tables[b"hmtx"]+4*min(glyph,self.count-1))

    def offset(self,glyph):
        tab = self.tables[b"loca"]
        return self.uint(tab+4*glyph) if self.long else 2*self.word(tab+2*glyph)

    def ink(self,glyph):
        pos = self.offset(glyph)
        if pos!=self.offset(glyph+1):
            return unpack_from(">hhhh",self.raw,self.tables[b"glyf"]+pos+2)
        return None
