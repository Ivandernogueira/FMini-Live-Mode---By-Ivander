"""FMini Live Mode bidirectional prototype protocol.
Derived from FMini-1 editor protocol and IN.02.2 source; see README.
"""
import time
from collections import deque
from threading import Lock
HEADER = [0xF0,0x7D,0x46,0x4C]
INFO, SET, DUMP, DESC, TRACK, WATCH, CHANGED, RELOAD, PATCH, PUT, REMOTE, DELTA, FREL, FREL_CHANGED = 1,3,4,5,27,22,23,24,82,83,90,91,92,93
# Only controls exposed by the established HTML editor are writable.
P_EDIT=(0,1,2,3,4,9,17,18,19,20,23,33,34,35,36,37)
G_EDIT=(0,4,5,8,9,10,11,12,15,21,24,25,26)
# Verified against eng_fmini.c / ui_fmini.c (IN.02.2).
B_EDIT=(0,1,2,3,4,5,6,7,8,9,10,11,14,15,16,17)
B_LIMITS={("B",i):(0,5 if i<3 else 6 if i<6 else 127) for i in B_EDIT}
# Separate keys for individual bits, so coalescing does not lose independent switches.
SWITCH_BITS={0:(12,1),1:(12,2),2:(12,4),3:(12,8),4:(12,16),
             5:(12,32),6:(12,64),7:(13,1),8:(13,2),9:(13,4)}
SWITCH_LIMITS={("S",i):(0,1) for i in SWITCH_BITS}
def switch_value(key,values):
    byte,mask=SWITCH_BITS[key[1]]
    item=values.get(("B",byte))
    return None if item is None else (int(bool(item[0]&mask)),*item[1:])
def glide_value(a):
    if len(a)<35 or a[:3]!=[0,0,0]: raise ValueError("PATCH invalido")
    return a[20] if a[16]&1 else 0

def edit_keys(m):
    return ([("P",i) for i in sorted(set(P_EDIT+tuple(range(m["pe"],m["pe"]+6)))) if i<m["pc"]]
            +[("G",i) for i in G_EDIT if i<m["gc"]])
def encode14(v):
    if not isinstance(v,int) or not -8192<=v<=8191: raise ValueError("Valor fora de 14 bits")
    v+=8192
    return [v&127,v>>7]
def frame(cmd, args=()):
    args=list(args)
    if any(not isinstance(x,int) or not 0<=x<128 for x in args):
        raise ValueError("Byte MIDI invalido")
    basic={INFO:[],DUMP:[],TRACK:[0],PATCH:[0,0],REMOTE:[0]}
    valid=(cmd in basic and args==basic[cmd]) or (cmd==WATCH and args in ([0],[1],[5]))
    valid=valid or (cmd in (SET,DESC) and len(args)==(4 if cmd==SET else 2) and args[0] in (0,1))
    valid=valid or (cmd==PUT and len(args)==34 and args[:2]==[0,0])
    valid=valid or (cmd==FREL and (args==[0] or (len(args)==2 and args[0]==1)))
    valid=valid or (cmd==8 and len(args)==3 and (args[1]|args[2]<<7)<200)
    valid=valid or (cmd==85 and len(args)==2 and (args[0]|args[1]<<7)<200)
    valid=valid or (cmd==86 and len(args)>=6 and (args[0]|args[1]<<7)<200 and 0<(args[2]|args[3]<<7)<=128 and len(args)==4+2*(args[2]|args[3]<<7) and all(x<16 for x in args[4:]))
    valid=valid or (cmd==87 and args in ([0],[1],[2]))
    valid=valid or (cmd==REMOTE and ((len(args)==2 and args[0]==2 and args[1]<=100) or (4<=len(args)<=15 and args[0]==1 and (args[1]|args[2]<<7)<200 and all(x in b'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -' for x in args[3:]))))
    if not valid: raise ValueError("Comando ou argumentos nao permitidos")
    return HEADER+[cmd]+args+[0xF7]
def descriptor(a,key):
    scope=0 if key[0]=="P" else 1
    if len(a)<11 or a[:2]!=[scope,key[1]]: raise ValueError("DESC invalido")
    lo,hi,default=val14(a,3),val14(a,5),val14(a,7)
    name,j=cstr(a,9)
    unit,j=cstr(a,j)
    if not lo<=default<=hi: raise ValueError("Limites DESC invalidos")
    return dict(lo=lo,hi=hi,default=default,name=name,unit=unit,fmt=a[2])
def set_args(key,value,limits):
    if key[0] not in ("P","G") or key not in limits: raise ValueError("Parametro protegido")
    lo,hi=limits[key]
    if not lo<=value<=hi: raise ValueError("Valor fora dos limites")
    return [0 if key[0]=="P" else 1,key[1],*encode14(value)]
def set_reply(a,key):
    if len(a)!=4 or a[:2]!=[0 if key[0]=="P" else 1,key[1]]:
        raise ValueError("SET sem confirmacao valida")
    return val14(a,2)
def patch_args(a,key,value):
    if len(a)<35 or a[:3]!=[0,0,0]:
        raise ValueError("Patch protegido ou invalido")
    data=list(a[3:35])
    if key in B_LIMITS:
        lo,hi=B_LIMITS[key]
        if not lo<=value<=hi: raise ValueError("Valor de patch fora dos limites")
        data[key[1]]=value
    elif key in SWITCH_LIMITS and value in (0,1):
        byte,mask=SWITCH_BITS[key[1]]
        data[byte]=(data[byte]|mask) if value else (data[byte]&~mask)
    else: raise ValueError("Patch protegido ou invalido")
    return [0,0]+data
def parse(raw):
    d=list(raw)
    if len(d)<6 or d[:4]!=HEADER or d[-1]!=247 or any(not 0<=x<128 for x in d[4:-1]):
        return None
    return d[4],d[5:-1]
def val14(a,i): return (a[i]|a[i+1]<<7)-8192
def cstr(a,i):
    j=a.index(0,i)
    return bytes(a[i:j]).decode("ascii",errors="replace"), j+1
def info(a):
    version,i=cstr(a,0)
    if not version.startswith("FELUCCA"): raise ValueError("Firmware desconhecido")
    n,pc,gc,_,pe=a[i:i+5]; i+=5
    engines=[]
    for _ in range(n):
        name,i=cstr(a,i); engines.append(name)
    proto=a[i+3] if a[i+1:i+3]==[86,1] else 0
    if proto<4 or not 0<pc<=127 or not 0<gc<=127: raise ValueError("Protocolo nao suportado")
    engine=next((engines.index(x) for x in ("FMINI","FMUG") if x in engines),None)
    if engine is None: raise ValueError("Motor FMINI ausente")
    release=".".join(map(str,a[-9:-6])) if a[-11:-9]==[73,1] and a[-6:-3]==[71,1,32] else None
    return dict(version=version,pc=pc,gc=gc,pe=pe,engine=engine,proto=proto,release=release,
                delta="IN0191" in version and a[-17:-14]==[90,1,1],
                remote=a[-14:-11]==[89,1,1],
                extras=a[-3:]==[72,1,1],
                frel=a[-20:-17]==[91,1,1] and "IN023" in version)
def dump(a,m):
    if len(a)!=2+2*(m["pc"]+m["gc"]) or a[0]!=m["engine"]: raise ValueError("DUMP invalido: selecione FMINI")
    return {**{("P",i):val14(a,2+2*i) for i in range(m["pc"])},
            **{("G",i):val14(a,2+2*(m["pc"]+i)) for i in range(m["gc"])}}
def patch(a,m):
    if len(a)<35 or a[:3]!=[0,0,0]: raise ValueError("PATCH invalido")
    d={("B",i):v for i,v in enumerate(a[3:35])}
    if m["extras"] and len(a)>37: d["X",0]=a[37]-4
    return d
def remote(a):
    if len(a)!=5 or a[0]!=0 or a[4]>100: raise ValueError("REMOTE invalido")
    slot=a[2]|a[3]<<7
    if a[1]==0 and slot<200: return {("X",1):slot,("X",2):a[4]}
    if a[1]==2 and slot==16383: return {("X",1):-1,("X",2):a[4]}
    raise ValueError("REMOTE: slot invalido")
def frel_reply(a,op):
    if len(a)!=3 or a[:2]!=[op,0] or not 0<=a[2]<=127:
        raise ValueError("Release do filtro sem confirmacao valida")
    return a[2]
def notification(cmd,a,m):
    if cmd==FREL_CHANGED and m.get("frel") and len(a)==1 and 0<=a[0]<=127:
        return (("R",0),a[0])
    if cmd==CHANGED and len(a)==4 and a[0] in (0,1) and a[1]<(m["pc"] if a[0]==0 else m["gc"]):
        return (("P" if a[0]==0 else "G",a[1]),val14(a,2))
    if cmd==DELTA and len(a)==3 and a[0]==0 and a[1]<32:
        return (("B",a[1]),a[2])
    return None
class Mailbox:
    """Latest value per parameter. Callback timestamps use monotonic clock."""
    def __init__(self):
        self.lock=Lock(); self.values={}; self.dirty={}; self.logs=deque(maxlen=200)
        self.count=0; self.coalesced=0; self.rtt=None; self.status="Desconectado"; self.meta={}
    def put(self,key,value,source,stamp):
        with self.lock:
            old=self.values.get(key)
            if old is not None and old[2]>stamp: return
            if old is not None and old[0]==value:
                self.values[key]=(value,source,stamp)
                return
            if key in self.dirty: self.coalesced+=1
            item=(value,source,stamp)
            self.values[key]=self.dirty[key]=item
            if source.startswith("Push"): self.count+=1
    def log(self,text):
        with self.lock: self.logs.append(time.strftime("%H:%M:%S")+" "+text)
    def take(self):
        with self.lock:
            d=self.dirty; self.dirty={}; logs=list(self.logs); self.logs.clear()
            return d,logs,self.count,self.coalesced,self.rtt,self.status,dict(self.meta)
