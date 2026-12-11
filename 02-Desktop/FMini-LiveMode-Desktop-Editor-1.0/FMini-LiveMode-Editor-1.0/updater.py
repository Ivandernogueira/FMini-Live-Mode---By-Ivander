"""Native port of FMini-1 updater / IN00.5, GPL-3.0-only.
Copyright (C) 2026 Leo Kuroshita, Hugelton Instruments; FMini-1 by Guilherme Ruppert.
"""
import binascii, queue, re, struct, time, hashlib
PRODUCT='SMK-37 Pro_900'; OTA='ota-'+PRODUCT
HS=[240,0,50,69,0,0,0,64,127,247]; UPGRADE=[240,34,36,53,127,247]

def enc(data):
    b=bytearray(data); k=65535
    for i in range(len(b)):
        b[i]^=k&255; k=((k<<1)^(0x1021 if k&32768 else 0))&65535
    return b

def files_ok(img):
    h=enc(img[:64]); crc=lambda a:binascii.crc_hqx(a,0)
    if len(h)!=64 or crc(h[2:])!=int.from_bytes(h[:2],'little'): return False
    count=int.from_bytes(h[8:10],'little')
    if not 1<=count<=8 or len(img)<64+80*count: return False
    types=set()
    for i in range(count):
        e=enc(img[64+80*i:144+80*i]); typ=int.from_bytes(e[:2],'little'); off,size=struct.unpack_from('<II',e,8)
        if off+size>len(img): return False
        if typ in (0,100):
            if not size or crc(img[off:off+size])!=int.from_bytes(e[4:6],'little'): return False
            types.add(typ)
    return types=={0,100}

def validate(raw):
    if not 960<=len(raw)<=16*1024*1024: raise ValueError('Tamanho FWSC invalido')
    product=''.join(chr((raw[i*48+47]-i-1)&255) for i in range(20) if raw[i*48+47]!=125)
    if product!=PRODUCT: raise ValueError('Firmware incompatível: '+product)
    if b'FELUCCA-LOADER-1' not in raw: raise ValueError('Loader FMini ausente')
    n=20
    while n<64 and (n+1)*48<=len(raw) and raw[n*48+47]==125: n+=1
    for k in dict.fromkeys([n,20]):
        img=b''.join(raw[i*48:i*48+47] for i in range(k))+raw[k*48:]
        if files_ok(img): return img,hashlib.sha256(raw).hexdigest()
    raise ValueError('CRC do firmware invalido')

def pack7(data):
    acc=bits=0; out=[]
    for b in data:
        acc|=b<<bits; bits+=8
        while bits>=7: out.append(acc&127); acc>>=7; bits-=7
    if bits: out.append(acc&127)
    return out

def unpack7(data):
    acc=bits=0; out=[]
    for b in data:
        acc|=(b&127)<<bits; bits+=7
        while bits>=8: out.append(acc&255); acc>>=8; bits-=8
    return bytes(out)

def identity(pkt):
    if not pkt or pkt[0]!=240 or pkt[-1]!=247:return None
    d=unpack7(pkt[1:-1])
    if len(d)!=34 or d[:3]!=b'\x00Y\x11' or int.from_bytes(d[3:6],'little')!=27 or d[-1]!=(~sum(d[6:-1])&255): return None
    return d[6:33].rstrip(b'\0').decode('ascii',errors='replace')

def request(pkt):
    if not pkt or pkt[0]!=240 or pkt[-1]!=247:return None
    d=unpack7(pkt[1:-1])
    if len(d)!=15 or d[:3]!=b'\x00Y0' or (~sum(d[6:14])&255)!=d[14]:return None
    return d[6],int.from_bytes(d[7:11],'little'),int.from_bytes(d[11:14],'little')

def response(addr,data,fl=0):
    n=len(data); body=bytes([0,89,48])+struct.pack('<HBBIH',n+8,0,fl,addr,n)+b'\0'+bytes(data)
    return [240,*pack7(body+bytes([~sum(body[6:])&255])),247]

def norm(name):return re.sub(r'\s+\d+$','',name).casefold().strip()
def pairs(ins,outs):
    return [(a,b) for a in ins for b in outs if norm(a)==norm(b) and re.search(r'smk|fmini|fm-1|ota|felucca|usb[- ]midi|composite|sinco|elite|mke-p37|starry',a,re.I)]

class Link:
    def __init__(self,rt,a,b):
        self.mi=rt.MidiIn(); self.mo=rt.MidiOut(); self.q=queue.Queue()
        try:
            self.mi.ignore_types(sysex=False,timing=True,active_sense=True)
            self.mi.set_callback(lambda ev,_:self.q.put(ev[0]) if ev[0] and ev[0][0]==240 else None)
            self.mi.open_port(self.mi.get_ports().index(a)); self.mo.open_port(self.mo.get_ports().index(b))
        except Exception: self.close(); raise
    def send(self,p):self.mo.send_message(p)
    def read(self,t):
        try:return self.q.get(timeout=max(0,t))
        except queue.Empty:return None
    def close(self):
        for p in (self.mi,self.mo):
            try:p.close_port()
            except Exception:pass

def find(rt,wanted,seconds):
    deadline=time.monotonic()+seconds
    while True:
        candidates=pairs(rt.MidiIn().get_ports(),rt.MidiOut().get_ports())
        if len(candidates)>1: raise RuntimeError("Mais de um dispositivo MIDI candidato; conecte somente o SMK-37")
        for a,b in candidates:
            try:l=Link(rt,a,b)
            except Exception:continue
            keep=False
            try:
                l.send(HS); end=time.monotonic()+1.5
                while time.monotonic()<end:
                    p=l.read(end-time.monotonic())
                    if p is None:break
                    id=identity(p)
                    if id in wanted:keep=True;return l,id
            finally:
                if not keep:l.close()
        if time.monotonic()>=deadline:raise RuntimeError('Controlador/loader compatível não identificado')
        time.sleep(.8)

def serve(l,img,finish,idle,progress):
    last=time.monotonic(); high=0
    while time.monotonic()-last<idle:
        p=l.read(1); r=request(p)
        if not r:continue
        fl,addr,n=r; last=time.monotonic()
        if addr in (0xe0000000,0xf0000000):
            l.send(response(addr,b'success\0'))
            if addr==finish:return
            continue
        if n>512 or addr+n>len(img):raise ValueError('Solicitação OTA fora da imagem')
        time.sleep(.01); l.send(response(addr,img[addr:addr+n],fl)); high=max(high,addr+n); progress(high/len(img))
    raise TimeoutError('Atualização interrompida. Não repita sem conferir o estado do controlador.')

def install(rt,img,progress,resume=False):
    l,id=find(rt,{OTA} if resume else {PRODUCT},5)
    if not resume:
        try:
            progress('Verificando firmware',0); l.send(UPGRADE); time.sleep(2)
            serve(l,img,0xe0000000,8,lambda x:progress('Verificando firmware',int(30*x)))
        finally:l.close()
        progress('Aguardando loader',30); time.sleep(3); l,id=find(rt,{OTA},30)
    try:
        progress('Gravando firmware — não desconecte',30); l.send(UPGRADE); time.sleep(2)
        serve(l,img,0xf0000000,180,lambda x:progress('Gravando firmware — não desconecte',30+int(65*x)))
    finally:l.close()
    progress('Aguardando reinicialização',95); time.sleep(3); l,id=find(rt,{PRODUCT},40); l.close(); progress('Identidade USB confirmada; confira a versão após reconectar',100)
