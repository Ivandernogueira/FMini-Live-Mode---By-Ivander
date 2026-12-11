"""FMini Live Mode Manager prototype - native USB MIDI bidirectional prototype."""
import csv
import json
from pathlib import Path
from presets import *
import updater
import queue
import threading
import time
from collections import deque
import sys
import rtmidi
from PySide6.QtCore import QTimer, Qt, QSignalBlocker
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,
    QLabel,QPushButton,QComboBox,QTableWidget,QTableWidgetItem,QHeaderView,
    QPlainTextEdit,QFileDialog,QMessageBox,QTabWidget,QDialog,QMenu,QLineEdit,QSpinBox,QProgressBar,QStyle,QGroupBox)
from protocol import *
from panel import SynthPanel, MetalDial

class Session(threading.Thread):
    def __init__(self, box, ports):
        super().__init__(daemon=True)
        self.box=box; self.ports=ports; self.stop=threading.Event()
        self.sync=threading.Event(); self.inbox=queue.Queue(maxsize=8192)
        self.overflow=threading.Event(); self.mi=None; self.mo=None
        self.m=None; self.reload_at=None; self.watch=False; self.delta=False
        self.raw_count=0; self.last_raw=None
        self.edit_lock=threading.Lock(); self.edits={}; self.inflight=None
        self.limits={}; self.glide_limits=None; self.ready=False; self.connected=False; self.legacy_backup=False; self.last_write=0
        self.job=None; self.busy=False; self.active_slot=None; self.active_name=""; self.baseline=None; self.job_result=None; self.saved_record=None; self.last_name_check=0; self.backup_records=None
    def submit(self,key,value):
        with self.edit_lock:
            if self.busy or not self.ready or self.stop.is_set() or self.reload_at is not None or self.sync.is_set() or key not in self.limits: return False
            lo,hi=self.limits[key]
            if not lo<=value<=hi: return False
            self.edits[key]=value
            return True
    def waiting(self,key):
        with self.edit_lock: return key in self.edits or self.inflight==key
    def discard_edits(self):
        with self.edit_lock: self.edits.clear()
    def next_edit(self):
        with self.edit_lock:
            if not self.edits: return None
            key=next(iter(self.edits)); self.inflight=key
            return key,self.edits.pop(key)
    def load_limits(self):
        for key in edit_keys(self.m):
            a=self.req(DESC,[0 if key[0]=="P" else 1,key[1]])
            d=descriptor(a,key)
            if d["hi"]>d["lo"]: self.limits[key]=(d["lo"],d["hi"])
        self.limits[("X",2)]=(0,100)
        self.limits.update(B_LIMITS)
        self.limits.update(SWITCH_LIMITS)
        if self.m.get("frel"): self.limits[("R",0)]=(0,127)
        # P38 is the live glide time. Only write it through the paired patch controls.
        if self.m["pc"]>38:
            d=descriptor(self.req(DESC,[0,38]),("P",38))
            if d["lo"]<=0 and d["hi"]>=127: self.glide_limits=(d["lo"],d["hi"])
        if self.glide_limits is None:
            self.limits.pop(("B",17),None); self.limits.pop(("S",7),None)
        with self.box.lock: self.box.meta["limits"]=dict(self.limits)
    def write_edit(self,key,value):
        if key==("X",2):
            a=self.req(REMOTE,[2,value]);
            if len(a)!=5 or a[:2]!=[2,0] or a[4]>100: raise ValueError("Master sem confirmação")
            self.box.put(key,a[4],"Confirmacao master",time.perf_counter())
        elif key==("R",0):
            if not self.m.get("frel") or key not in self.limits or not 0<=value<=127:
                raise ValueError("Release protegido")
            started=time.perf_counter()
            actual=frel_reply(self.req(FREL,[1,value]),1)
            self.box.put(key,actual,"Confirmacao 92",started)
            if actual!=value: self.box.log(f"Release: solicitado {value}, confirmado {actual}")
        elif key[0] in ("B","S"):
            # Read fresh patch; bit-level edits preserve unrelated switches.
            a=self.req(PATCH,[0,0])
            if self.reload_at is not None or self.sync.is_set():
                self.box.log("Edicao cancelada: preset mudou ou sincronizacao solicitada")
                return
            args=patch_args(a,key,value)
            if a[3:35]!=args[2:]:
                if self.req(PUT,args)!=[0,0,0]: raise ValueError("PUT recusado")
            started=time.perf_counter()
            confirmed=self.req(PATCH,[0,0])
            for k,v in patch(confirmed,self.m).items(): self.box.put(k,v,"Confirmacao 83",started)
            if key in (("B",17),("S",7)) and self.reload_at is None and not self.sync.is_set():
                # Same paired operation as the approved HTML editor:
                # saved time stays in FG_GLID, P_GLIDE is zero when disabled.
                if self.glide_limits is None: raise ValueError("GLIDE indisponivel")
                actual=set_reply(self.req(SET,set_args(("P",38),glide_value(confirmed),{("P",38):self.glide_limits})),("P",38))
                self.box.put(("P",38),actual,"Confirmacao GLIDE",time.perf_counter())
                if actual!=glide_value(confirmed): raise ValueError("GLIDE nao confirmado")
            if key[0]=="B": actual=confirmed[3+key[1]]
            else:
                byte,mask=SWITCH_BITS[key[1]]
                actual=int(bool(confirmed[3+byte]&mask))
            if actual!=value: self.box.log(f"{key}: solicitado {value}, confirmado {actual}")
        else:
            a=self.req(SET,set_args(key,value,self.limits))
            actual=set_reply(a,key)
            self.box.put(key,actual,"Confirmacao 3",time.perf_counter())
            if actual!=value: self.box.log(f"{key}: solicitado {value}, confirmado {actual}")
        self.last_write=time.monotonic()

    def signature(self):
        with self.box.lock:
            return {k:v[0] for k,v in self.box.values.items() if (k in self.limits and k[0] in ('P','B','R') and k!=('P',23)) or k in (('B',12),('B',13),('X',0))}
    def preset_state(self,force=False,from_snapshot=False):
        a=remote(self.req(REMOTE,[0])); slot=a['X',1]
        for k,v in a.items(): self.box.put(k,v,"Leitura 90",time.perf_counter())
        changed=slot!=self.active_slot
        if changed and not from_snapshot and not force:
            self.snapshot(); return
        if changed or force or time.monotonic()-self.last_name_check>=4:
            rec=decode_record(self.req(REC,slot_args(slot)),slot) if slot>=0 else None
            self.last_name_check=time.monotonic()
            if changed or force:
                self.baseline=self.signature()
            elif rec!=self.saved_record:
                self.backup_records=None
                # A physical save may occur while other edits are in flight; keep the dirty indicator conservative.
            self.saved_record=rec
            self.active_slot=slot
            self.active_name=record(rec)[1].decode('ascii') if rec else ''
        with self.box.lock: self.box.meta.update(preset_name=self.active_name,active_slot=slot)
    def enqueue_job(self,kind,*args):
        with self.edit_lock:
            if not (self.ready or (kind=="backup" and self.connected and self.legacy_backup)) or self.busy or self.stop.is_set() or self.reload_at is not None or self.sync.is_set(): return False
            self.busy=True; self.job=(kind,args); self.job_result=None; return True
    def progress(self,msg,n=0):
        with self.box.lock: self.box.meta['operation']=(msg,n)
    def guard_slot(self,slot):
        if remote(self.req(REMOTE,[0]))['X',1]!=slot: raise ValueError('Preset ativo mudou; operação cancelada')
    def do_job(self,kind,args):
        if kind=='select':
            slot,=args; a=self.req(PRESET,[self.m['engine'],*slot_args(slot)])
            if len(a)!=2 or a[0]!=self.m['engine']: raise ValueError('Seleção sem confirmação')
            time.sleep(.08); self.reload_at=None; self.snapshot(); self.guard_slot(slot); self.preset_state(True)
            return 'Preset carregado'
        if kind=='save':
            slot,name=args; name=clean_name(name); self.guard_slot(slot)
            a=self.req(REMOTE,[1,*slot_args(slot),*name.encode('ascii')],5)
            if len(a)!=5 or a[:2]!=[1,0] or a[2:4]!=slot_args(slot): raise ValueError('Gravação sem confirmação: '+str(a))
            self.reload_at=None; self.snapshot(); self.preset_state(True)
            if self.active_name!=name: raise ValueError('Nome não confirmado na memória')
            self.backup_records=None
            return 'Preset salvo: '+name
        if kind=='import':
            slot,o=args; name,data,values=import_sound(o,self.m,self.limits); self.guard_slot(slot)
            if self.req(PUT,[0,0,*data])!=[0,0,0]: raise ValueError('Patch recusado')
            for k,v in values.items(): self.guard_slot(slot); self.write_edit(k,v)
            if self.glide_limits is not None:
                a=self.req(PATCH,[0,0]); set_reply(self.req(SET,set_args(('P',38),glide_value(a),{('P',38):self.glide_limits})),('P',38))
            self.reload_at=None; self.snapshot(); self.guard_slot(slot)
            return ('Importado para edição; salve para gravar',name)
        if kind=='export':
            slot,name,path=args; self.guard_slot(slot)
            def capture():
                p=self.req(DUMP,[]); b=self.req(PATCH,[0,0]); r=self.req(FREL,[0]) if self.m.get('frel') else None
                return export_sound(name,b,p,self.m,self.limits,r)
            first=capture(); self.guard_slot(slot)
            second=capture(); self.guard_slot(slot)
            if self.reload_at is not None or self.sync.is_set() or first!=second:
                raise ValueError('Timbre mudou durante a exportação. Pare de ajustar os controles e tente novamente.')
            write_sound_file(path,second)
            return 'Preset exportado: '+Path(path).name
        if kind=='backup':
            path,=args; recs=[]
            for i in range(200):
                recs.append(decode_record(self.req(REC,slot_args(i),3),i)); self.progress(f'Backup {i+1}/200',(i+1)//2)
            # Write only complete backups, with atomic replacement.
            path=Path(path); tmp=path.with_name(path.name+'.tmp'); tmp.write_text(json.dumps(backup_object(recs),ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(path)
            self.backup_records=recs
            return 'Backup completo dos 200 presets'
        if kind=='restore':
            recs,=args; backup_object(recs); asked=False; self.backup_records=None
            try:
                a=self.req(RESTORE,[0]); asked=True
                if a!=[0,0,1]: raise ValueError('Restauração recusada')
                self.progress('Confirme YES no controlador',0); end=time.monotonic()+90
                while True:
                    time.sleep(.3); a=self.req(RESTORE,[1]);
                    if a==[1,0,2]: break
                    if a!=[1,0,1] or time.monotonic()>end: raise ValueError('Restauração não autorizada')
                for i,r in enumerate(recs):
                    a=self.req(RPUT,[*slot_args(i),len(r)&127,len(r)>>7,*[x for b in r for x in (b&15,b>>4)]],8)
                    if a!=slot_args(i)+[0]: raise ValueError(f'Restauração parcial; falha no slot {i:03d}')
                    self.progress(f'Restaurando {i+1}/200',(i+1)//2)
            finally:
                if asked: self.req(RESTORE,[2])
            self.reload_at=None; self.snapshot(); self.preset_state(True)
            return 'Restauração dos 200 presets confirmada'
        if kind=='verify_backup':
            if self.backup_records is None: raise ValueError('Faça outro backup completo')
            for i,r in enumerate(self.backup_records):
                if decode_record(self.req(REC,slot_args(i),3),i)!=r:
                    self.backup_records=None
                    raise ValueError('Presets mudaram após o backup; faça um novo backup')
                self.progress(f'Conferindo backup {i+1}/200',(i+1)//2)
            return ('Backup verificado para atualização',None)
        raise ValueError('Operação desconhecida')
    def callback(self,event,_):
        raw,_delta=event
        try: self.inbox.put_nowait((list(raw),time.perf_counter()))
        except queue.Full: self.overflow.set()
    def event(self, raw, stamp):
        f=parse(raw)
        if f is None:
            if raw and raw[0]!=240:
                self.raw_count+=1
                self.last_raw=raw
            return None
        cmd,a=f
        if cmd==RELOAD:
            if self.m: self.reload_at=time.monotonic()+.08; self.discard_edits()
            self.box.log("RELOAD: nova leitura solicitada")
            return None
        if cmd in (CHANGED,DELTA,FREL_CHANGED):
            n=notification(cmd,a,self.m) if self.m else None
            if n: self.box.put(*n,"Push "+str(cmd),stamp)
            return None
        return cmd,a
    def req(self,cmd,args=(),timeout=1.8):
        if self.stop.is_set() and cmd!=WATCH: raise InterruptedError()
        start=time.perf_counter()
        self.mo.send_message(frame(cmd,args))
        while time.perf_counter()-start<timeout:
            if self.overflow.is_set(): raise RuntimeError("Fila MIDI cheia; reconecte.")
            if self.stop.is_set() and cmd!=WATCH: raise InterruptedError()
            try: raw,stamp=self.inbox.get(timeout=.025)
            except queue.Empty: continue
            ans=self.event(raw,stamp)
            if ans is not None and ans[0]==cmd:
                with self.box.lock: self.box.rtt=(cmd,max(0,(stamp-start)*1000))
                return ans[1]
        raise TimeoutError("Sem resposta ao comando "+str(cmd))
    def read(self,cmd,args,decoder,source):
        started=time.perf_counter()
        a=self.req(cmd,args)
        for k,v in decoder(a).items(): self.box.put(k,v,source,started)
    def snapshot(self):
        self.read(DUMP,[],lambda a:dump(a,self.m),"Leitura 4")
        self.read(PATCH,[0,0],lambda a:patch(a,self.m),"Leitura 82")
        if self.m.get("frel"):
            self.read(FREL,[0],lambda a:{("R",0):frel_reply(a,0)},"Leitura 92")
        self.preset_state(from_snapshot=True)
        self.box.log("Sincronizacao concluida")
    def probe_update_identity(self):
        self.mo.send_message(updater.HS)
        end=time.monotonic()+2.0
        while time.monotonic()<end and not self.stop.is_set():
            try: raw,stamp=self.inbox.get(timeout=.05)
            except queue.Empty: continue
            ident=updater.identity(raw)
            if ident==updater.PRODUCT: return ident
            if ident is not None: raise ValueError('Modelo incompatível: '+ident)
        raise TimeoutError('Identidade SMK-37 Pro não confirmada')
    def update_only(self):
        # Do not send SET, WATCH, TRACK or proprietary Live Mode commands.
        self.probe_update_identity()
        self.legacy_backup=bool(self.m and self.m.get('proto')==4 and self.m.get('extras'))
        self.connected=True
        with self.box.lock:
            self.box.meta.update(model='SMK-37 Pro',update_only=True,legacy_backup=self.legacy_backup)
        self.box.status='Conectado - atualização (edição indisponível)'
        next_probe=time.monotonic()+4
        while not self.stop.is_set():
            if self.job is not None:
                kind,args=self.job; self.job=None
                try:
                    if kind!='backup' or not self.legacy_backup: raise ValueError('Operação indisponível')
                    self.job_result=(True,self.do_job(kind,args))
                except Exception as ex:
                    self.job_result=(False,str(ex)); self.box.log('Backup: '+str(ex))
                    if isinstance(ex,TimeoutError): self.legacy_backup=False; self.box.meta['legacy_backup']=False
                finally: self.busy=False
                next_probe=time.monotonic()+4
            elif time.monotonic()>=next_probe:
                self.probe_update_identity(); next_probe=time.monotonic()+4
            else:
                try: self.inbox.get(timeout=.05)
                except queue.Empty: pass
    def run(self):
        try:
            self.box.status="Conectando..."
            self.mi=rtmidi.MidiIn(); self.mo=rtmidi.MidiOut()
            ip,op=self.ports
            ins=self.mi.get_ports(); outs=self.mo.get_ports()
            if ip not in ins or op not in outs: raise RuntimeError("Porta desapareceu")
            self.mi.ignore_types(sysex=False,timing=True,active_sense=True)
            self.mi.set_callback(self.callback)
            self.mi.open_port(ins.index(ip)); self.mo.open_port(outs.index(op))
            self.box.log("Portas: "+ip+" / "+op)
            try:
                self.m=info(self.req(INFO))
            except (TimeoutError,ValueError,IndexError) as ex:
                self.box.log('INFO de edição indisponível: '+str(ex)); self.m=None
            if self.m:
                self.box.meta=dict(self.m)
                self.box.log("INFO "+self.m["version"]+"; delta="+str(self.m["delta"]))
            else:
                self.box.meta={'version':'Não identificada'}
            if not self.m or not self.m["remote"]:
                self.update_only(); return
            self.req(TRACK,[0])
            # Enable WATCH before reading snapshots so changes during initialization are not missed.
            ans=self.req(WATCH,[5 if self.m["delta"] else 1])
            if not ans or not ans[0]&1: raise RuntimeError("WATCH nao aceito")
            self.watch=True; self.delta=bool(ans[0]&4)
            self.box.meta["watch"]=ans[0]
            self.box.log("WATCH resposta: "+str(ans))
            self.box.status="Lendo limites dos parametros..."
            self.load_limits()
            self.snapshot()
            with self.edit_lock: self.ready=True; self.connected=True
            self.box.meta["model"]="SMK-37 Pro"
            self.box.status="Conectado - edicao bidirecional"
            now=time.monotonic(); next_remote=now+.8; next_patch=now+1.5; next_dump=now+15
            raw_report=now
            while not self.stop.is_set():
                if self.overflow.is_set(): raise RuntimeError("Fila MIDI cheia; reconecte.")
                try:
                    raw,stamp=self.inbox.get(timeout=.005); self.event(raw,stamp)
                    for _ in range(127):
                        try: raw,stamp=self.inbox.get_nowait()
                        except queue.Empty: break
                        self.event(raw,stamp)
                except queue.Empty: pass
                now=time.monotonic()
                if self.sync.is_set() or (self.reload_at is not None and now>=self.reload_at):
                    with self.edit_lock: self.ready=False; self.edits.clear()
                    self.sync.clear(); self.reload_at=None
                    self.snapshot()
                    with self.edit_lock: self.ready=True
                    now=time.monotonic()
                    next_remote=now+.8; next_patch=now+1.5; next_dump=now+15
                elif self.reload_at is not None:
                    continue
                elif now-self.last_write>=.025 and (job:=self.next_edit()) is not None:
                    try: self.write_edit(*job)
                    finally:
                        with self.edit_lock: self.inflight=None
                elif self.job is not None and not self.edits and self.inflight is None:
                    kind,args=self.job; self.job=None
                    try:
                        result=self.do_job(kind,args); self.job_result=(True,result)
                    except Exception as ex:
                        self.job_result=(False,str(ex)); self.box.log('Operação: '+str(ex))
                        self.sync.set()
                        if isinstance(ex,TimeoutError): self.stop.set()
                    finally: self.busy=False
                elif now>=next_dump and now-self.last_write>=.15:
                    self.snapshot(); now=time.monotonic()
                    next_remote=now+.8; next_patch=now+1.5; next_dump=now+15
                elif now>=next_remote and now-self.last_write>=.10:
                    self.preset_state(); next_remote=time.monotonic()+.8
                elif now>=next_patch and now-self.last_write>=.10:
                    self.read(PATCH,[0,0],lambda a:patch(a,self.m),"Leitura 82")
                    next_patch=time.monotonic()+(1.5 if self.delta else .25)
                if now-raw_report>=.25:
                    with self.box.lock:
                        self.box.meta["raw_count"]=self.raw_count
                        self.box.meta["last_raw"]=self.last_raw
                    raw_report=now
        except InterruptedError: pass
        except Exception as ex:
            self.box.log("ERRO: "+str(ex)); self.box.status="Erro: "+str(ex)
        finally:
            with self.edit_lock: self.ready=False; self.connected=False; self.edits.clear(); self.inflight=None; self.busy=False
            try:
                if self.watch and self.mo and self.mo.is_port_open(): self.mo.send_message(frame(WATCH,[0]))
            except Exception: pass
            for port in (self.mi,self.mo):
                if port:
                    try: port.close_port()
                    except Exception: pass
            if self.stop.is_set(): self.box.status="Desconectado"
            self.box.log("Portas fechadas")

PATCH_NAMES=["OSC 1 Range","OSC 2 Range","OSC 3 Range","OSC 1 Wave","OSC 2 Wave","OSC 3 Wave","Detune 2","Detune 3","Mixer OSC 1","Mixer OSC 2","Mixer OSC 3","Noise","Switches 1","Switches 2","Tune","Mod Mix","KBD Ctrl","Glide"]
P_NAMES={0:"Volume do preset",1:"Amp Attack",2:"Amp Decay",3:"Amp Sustain",4:"Amp Release",9:"LFO Rate",17:"ARP Mode",18:"ARP Rate",19:"ARP Octave",20:"ARP Gate",23:"ARP Hold",33:"Drive Gain",34:"Chorus Mix",35:"Delay Mix",36:"Reverb Mix",37:"Voices",38:"Glide"}
G_NAMES={0:"BPM",4:"Delay Type",5:"Delay Feedback",8:"Reverb Decay",9:"Reverb Tone",10:"Chorus Rate",11:"Chorus Depth",12:"Drive Output",15:"Drive Type",21:"Chorus Type",24:"Reverb Type",25:"Drive Tone",26:"Delay Time"}
def label(key,meta):
    s,i=key
    if s=="R": return "Filter Release"
    if s=="X": return ["Oitava","Preset ativo","Master (%)"][i]
    if s=="B": return PATCH_NAMES[i] if i<len(PATCH_NAMES) else "Patch byte "+str(i)
    if s=="G": return G_NAMES.get(i,"Global "+str(i))
    pe=meta.get("pe",999)
    names=["Cutoff","Emphasis","Contour","Filter Attack","Filter Decay","Filter Sustain","Parametro engine 6","Slot / OWN"]
    if pe<=i<pe+len(names): return names[i-pe]
    return P_NAMES.get(i,"Parametro "+str(i))
class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("FMini Live Mode - Editor | 1.0")
        self.resize(1180,720); self.setMinimumSize(760,500); self.box=Mailbox(); self.session=None
        self.rows={}; self.samples=deque(maxlen=50000); self.timings=deque(maxlen=2000)
        self.display_values={}; self.meta={}; self.last_metrics=0
        w=QWidget(); self.setCentralWidget(w); v=QVBoxLayout(w)
        title=QLabel("FMini Live Mode - Editor"); title.setObjectName("title"); v.addWidget(title)
        v.addWidget(QLabel("By Ivander Nogueira | 1.0"))
        v.addWidget(QLabel("Based on FMini-1 by Ruppert"))
        self.ota_thread=None; self.ota_events=queue.Queue(); self.firmware=None; self.fw_path=None; self.flash_pending=None
        self.backup_done=False; self.name_slot=None; self.saved_name=''; self.name_edited=False
        line=QHBoxLayout(); v.addLayout(line)
        self.public_status=QLabel("●  Desconectado"); line.addWidget(self.public_status)
        self.model_label=QLabel("Nenhum controlador"); line.addWidget(self.model_label); line.addStretch()
        self.conn=QPushButton("Conectar"); self.conn.clicked.connect(self.toggle_connection); line.addWidget(self.conn)
        self.tab=QTabWidget(); v.addWidget(self.tab,1)
        self.panel=SynthPanel(self.submit_panel); self.tab.addTab(self.panel,"Parâmetros")
        self.panel.slot_select.activated.connect(self.select_preset)
        self.panel.name_edit.textEdited.connect(self.name_changed)
        self.panel.save_button.clicked.connect(self.save_preset)
        self.panel.upload_button.clicked.connect(self.upload_preset)
        self.panel.export_button.clicked.connect(self.export_preset)
        self.panel.save_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.panel.upload_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowDown))
        self.panel.export_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowUp))
        updates=QWidget(); u=QVBoxLayout(updates); self.tab.addTab(updates,"Atualizações")
        fw=QGroupBox("ATUALIZAÇÃO DE FIRMWARE"); f=QVBoxLayout(fw); u.addWidget(fw)
        self.fw_status=QLabel("Firmware: —"); f.addWidget(self.fw_status)
        self.file_status=QLabel("Nenhum arquivo FWSC selecionado"); self.file_status.setWordWrap(True); f.addWidget(self.file_status)
        row=QHBoxLayout(); f.addLayout(row)
        self.choose_fw=QPushButton("Selecionar firmware"); self.choose_fw.clicked.connect(self.pick_firmware); row.addWidget(self.choose_fw)
        self.flash_btn=QPushButton("Atualizar firmware"); self.flash_btn.clicked.connect(lambda:self.flash(False)); row.addWidget(self.flash_btn)
        self.resume_btn=QPushButton("Retomar atualização (loader)"); self.resume_btn.clicked.connect(lambda:self.flash(True)); row.addWidget(self.resume_btn)
        bk=QGroupBox("BACKUP DOS PRESETS (000–199)"); b=QHBoxLayout(bk); u.addWidget(bk)
        self.backup_btn=QPushButton("Fazer backup"); self.backup_btn.clicked.connect(self.backup_presets); b.addWidget(self.backup_btn)
        self.restore_btn=QPushButton("Restaurar backup"); self.restore_btn.clicked.connect(self.restore_presets); b.addWidget(self.restore_btn)
        self.operation=QLabel("Pronto"); self.operation.setWordWrap(True); u.addWidget(self.operation)
        self.progress_bar=QProgressBar(); self.progress_bar.setRange(0,100); u.addWidget(self.progress_bar)
        u.addStretch(); warning=QLabel("Faça backup dos seus presets antes de instalar seu novo firmware."); warning.setStyleSheet("color:#e4cc8e;"); u.addWidget(warning)
        self.diagnostics=QDialog(self)
        self.diagnostics.setWindowTitle("FMini — Diagnóstico avançado")
        self.diagnostics.resize(1050,620)
        dv=QVBoxLayout(self.diagnostics)
        self.status=QLabel("Desconectado"); self.status.setWordWrap(True); dv.addWidget(self.status)
        self.metrics=QLabel("WATCH: -- | Notificacoes: -- | RTT: -- | Recebimento -> GUI: --"); self.metrics.setWordWrap(True); dv.addWidget(self.metrics)
        self.raw=QLabel("MIDI comum: --"); dv.addWidget(self.raw)
        line=QHBoxLayout(); dv.addLayout(line)
        self.sync=QPushButton("Sincronizar agora"); self.sync.clicked.connect(lambda: self.session and self.session.sync.set()); line.addWidget(self.sync)
        self.export=QPushButton("Exportar diagnostico CSV"); self.export.clicked.connect(self.save_csv); line.addWidget(self.export)
        self.reset=QPushButton("Zerar medicoes"); self.reset.clicked.connect(self.reset_stats); line.addWidget(self.reset)
        self.filter=QComboBox(); self.filter.addItems(["Todos","Parâmetros do synth","Bytes do patch","Globais","Estado"]); self.filter.currentIndexChanged.connect(self.filter_rows); line.addWidget(self.filter)
        self.diag_tabs=QTabWidget(); dv.addWidget(self.diag_tabs,1)
        self.table=QTableWidget(0,5); self.table.setHorizontalHeaderLabels(["ID","Parametro","Valor bruto","Origem","Recebimento > GUI (ms)"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers); self.table.setSortingEnabled(False)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0,65); self.table.setColumnWidth(2,100); self.table.setColumnWidth(3,120); self.table.setColumnWidth(4,190)
        self.table.verticalHeader().setVisible(False)
        self.diag_tabs.addTab(self.table,"Parametros ao vivo")
        vis=QWidget(); vv=QVBoxLayout(vis)
        vv.addWidget(QLabel("Selecione um parametro e mova o controle. Os valores confirmados pelo synth aparecem abaixo."))
        self.focus=QComboBox(); vv.addWidget(self.focus)
        self.bar=MetalDial(); self.bar.setRange(-8192,8191); self.bar.setFixedSize(150,150); self.bar.setEnabled(False); vv.addWidget(self.bar,0,Qt.AlignmentFlag.AlignHCenter)
        self.bar.valueChanged.connect(self.edit_focus)
        self.edit_status=QLabel("Selecione um parametro editavel."); vv.addWidget(self.edit_status)
        self.focusval=QLabel("--"); self.focusval.setAlignment(Qt.AlignmentFlag.AlignCenter); vv.addWidget(self.focusval); vv.addStretch()
        self.focus.currentIndexChanged.connect(self.update_focus)
        self.diag_tabs.addTab(vis,"Teste visual")
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); self.log.document().setMaximumBlockCount(300); self.diag_tabs.addTab(self.log,"Registro USB")
        dv.addWidget(QLabel("Use o modo normal do synth para testar os parametros internos. Feche o editor HTML antes de conectar."))
        self.diag_tabs.currentChanged.connect(lambda _ : self.update_focus())
        close_diag=QPushButton("Fechar"); close_diag.clicked.connect(self.diagnostics.hide); dv.addWidget(close_diag,0,Qt.AlignmentFlag.AlignRight)
        self.timer=QTimer(self); self.timer.setTimerType(Qt.TimerType.PreciseTimer); self.timer.timeout.connect(self.tick); self.timer.start(16)
        from PySide6.QtGui import QShortcut,QKeySequence
        self.diag_shortcut=QShortcut(QKeySequence("Ctrl+Shift+D"),self); self.diag_shortcut.activated.connect(self.open_diagnostics)
    def open_diagnostics(self):
        self.diagnostics.show()
        self.diagnostics.raise_()
        self.diagnostics.activateWindow()
    def toggle_connection(self):
        if self.session and self.session.is_alive(): self.disconnect()
        else: self.connect_device()
    def connect_device(self):
        if self.session and self.session.is_alive(): return
        try:
            pairs=updater.pairs(rtmidi.MidiIn().get_ports(),rtmidi.MidiOut().get_ports())
            if len(pairs)!=1: raise ValueError('Conecte apenas um SMK-37 e feche outros editores MIDI.')
            a,b=pairs[0]
        except Exception as ex: QMessageBox.warning(self,'MIDI',str(ex)); return
        self.box=Mailbox(); self.rows.clear(); self.display_values.clear(); self.table.setRowCount(0); self.focus.clear()
        self.samples.clear(); self.timings.clear(); self.log.clear(); self.name_slot=None; self.name_edited=False; self.backup_done=False
        self.panel.refresh({}, {}, None, "Conectando")
        self.session=Session(self.box,(a,b)); self.session.start()
    def ready(self):
        s=self.session
        return bool(s and s.is_alive() and s.ready and not s.busy and not s.stop.is_set() and s.reload_at is None and not s.sync.is_set())
    def backup_ready(self):
        s=self.session
        return self.ready() or bool(s and s.is_alive() and s.connected and s.legacy_backup and not s.busy and not s.stop.is_set())
    def name_changed(self,_): self.name_edited=True
    def confirm(self,text): return QMessageBox.question(self,'FMini',text)==QMessageBox.StandardButton.Yes
    def job(self,kind,*args):
        if not (self.backup_ready() if kind=="backup" else self.ready()) or not self.session.enqueue_job(kind,*args):
            QMessageBox.warning(self,'FMini','Controlador ocupado ou desconectado.'); return False
        self.operation.setText('Processando…'); self.progress_bar.setValue(0); return True
    def select_preset(self,index):
        slot=self.panel.slot_select.itemData(index)
        if slot is None or slot==self.name_slot:return
        if (self.name_edited or self.dirty()) and not self.confirm('Descartar alterações não salvas e carregar outro preset?'):return
        if self.job('select',slot):self.name_edited=False
    def dirty(self):
        s=self.session
        return bool(s and s.baseline is not None and s.signature()!=s.baseline)
    def save_preset(self):
        if not self.ready() or self.name_slot is None or self.name_slot<0:return
        slot=self.name_slot
        try:name=clean_name(self.panel.name_edit.text())
        except ValueError as e:QMessageBox.warning(self,'Nome',str(e));return
        if self.confirm(f'Substituir preset {slot:03d} — {name}?'):
            self.job('save',slot,name)
    def upload_preset(self):
        if not self.ready() or self.name_slot is None or self.name_slot<0:return
        slot=self.name_slot
        path,_=QFileDialog.getOpenFileName(self,'Importar preset','','Preset JSON (*.json)')
        if not path:return
        try:
            o=json.loads(Path(path).read_text(encoding='utf-8-sig')); import_sound(o,self.session.m,self.session.limits)
        except Exception as e:QMessageBox.warning(self,'Preset',str(e));return
        if self.confirm('Carregar este timbre na edição atual? Não grava até pressionar Salvar.'):self.job('import',slot,o)
    def export_preset(self):
        if not self.ready() or self.name_slot is None or self.name_slot<0:return
        slot=self.name_slot
        try:name=clean_name(self.panel.name_edit.text())
        except ValueError as e:QMessageBox.warning(self,'Nome',str(e));return
        default=f'{slot:03d}-{name.lower().replace(" ","-")}.json'
        path,_=QFileDialog.getSaveFileName(self,'Exportar preset atual',default,'Preset JSON (*.json)')
        if not path:return
        if Path(path).suffix.lower()!='.json':
            path=str(Path(path).with_suffix('.json'))
            if Path(path).exists() and not self.confirm('Substituir o arquivo '+Path(path).name+'?'):return
        if self.name_slot!=slot:
            QMessageBox.warning(self,'FMini','Preset ativo mudou; exportação cancelada.');return
        self.job('export',slot,name,path)
    def backup_presets(self):
        if not self.backup_ready():return
        path,_=QFileDialog.getSaveFileName(self,'Backup dos 200 presets','FMini-backup.bkp','Backup (*.bkp)')
        if path:self.job('backup',path)
    def restore_presets(self):
        if not self.ready():return
        path,_=QFileDialog.getOpenFileName(self,'Restaurar backup','','Backup (*.bkp *.json)')
        if not path:return
        try:recs=read_backup(json.loads(Path(path).read_text(encoding='utf-8-sig')))
        except Exception as e:QMessageBox.warning(self,'Backup',str(e));return
        if self.confirm('Substituir TODOS os 200 presets? Faça backup primeiro. Confirme YES também no controlador. Não altere os controles durante a operação.'):self.job('restore',recs)
    def pick_firmware(self):
        path,_=QFileDialog.getOpenFileName(self,'Selecionar firmware','','Firmware (*.fwsc)')
        if not path:return
        try:
            self.firmware,sha=updater.validate(Path(path).read_bytes()); self.fw_path=path
            self.file_status.setText(Path(path).name+' | CRC OK | SHA256 '+sha[:16]+'…')
        except Exception as e:self.firmware=None; self.file_status.setText(str(e))
    def flash(self,resume):
        if self.firmware is None or (self.ota_thread and self.ota_thread.is_alive()):return
        if self.session and self.session.busy:return
        if not resume:
            msg=QMessageBox(self); msg.setWindowTitle('Atualização de firmware')
            msg.setIcon(QMessageBox.Icon.Warning)
            msg.setText('Faça backup dos seus presets antes de instalar seu novo firmware.')
            msg.setInformativeText('O backup é opcional. Seus presets podem ser perdidos. Não desconecte o USB nem desligue o computador. O atualizador ainda é experimental.')
            backup=msg.addButton('Fazer backup',QMessageBox.ButtonRole.ActionRole)
            backup.setEnabled(self.backup_ready())
            proceed=msg.addButton('Continuar atualização',QMessageBox.ButtonRole.AcceptRole)
            cancel=msg.addButton('Cancelar',QMessageBox.ButtonRole.RejectRole)
            msg.setDefaultButton(cancel); msg.exec()
            if msg.clickedButton()==backup: self.backup_presets(); return
            if msg.clickedButton()!=proceed:return
        elif not self.confirm('Retomar atualização pelo loader do SMK-37 Pro? Não desconecte o USB. A recuperação física ainda não foi validada.'):return
        # The updater independently verifies the USB product identity before writing.
        self.start_flash(self.firmware,resume)
    def start_flash(self,img,resume):
        if self.session and self.session.is_alive():self.session.stop.set()
        self.backup_done=False
        session=self.session
        def work():
            try:
                if session and session.is_alive():session.join(5)
                if session and session.is_alive():raise RuntimeError('Portas MIDI ainda ocupadas')
                updater.install(rtmidi,img,lambda msg,n:self.ota_events.put((msg,n)),resume)
            except Exception as e:self.ota_events.put(('Falha: '+str(e),-1))
        self.ota_thread=threading.Thread(target=work,daemon=True); self.ota_thread.start()
    def disconnect(self):
        if self.session: self.session.stop.set()
    def reset_stats(self):
        self.samples.clear(); self.timings.clear()
        with self.box.lock: self.box.count=0; self.box.coalesced=0
    def filter_rows(self):
        group=[None,"P","B","G","X"][self.filter.currentIndex()]
        for k,r in self.rows.items(): self.table.setRowHidden(r,group is not None and group!=("P" if k[0]=="R" else k[0]))
    def submit_panel(self,key,value):
        return bool(self.session and self.session.is_alive() and self.session.submit(key,value))
    def edit_focus(self,value):
        k=self.focus.currentData()
        if k and self.session and self.bar.isEnabled():
            if self.session.submit(tuple(k),value):
                self.edit_status.setText(f"Solicitado: {value} | aguardando confirmacao")
    def update_focus(self):
        k=self.focus.currentData()
        if not k:
            self.bar.setEnabled(False); return
        k=tuple(k); x=self.display_values.get(k)
        if x is None:
            self.bar.setEnabled(False); return
        val,src,delay=x
        limits=self.meta.get("limits",{})
        editable=bool(self.session and self.session.ready and self.session.is_alive()
                      and not self.session.busy and self.session.reload_at is None and not self.session.sync.is_set() and k in limits)
        if not editable or getattr(self,"focus_key",None)!=k: self.bar.cancel_drag()
        self.bar.setEnabled(editable)
        pending=editable and self.session.waiting(k)
        lo,hi=limits.get(k,(0,127) if k[0]=="B" else ((-3,3) if k==("X",0) else (-1,200) if k==("X",1) else (0,100) if k==("X",2) else (-8192,8191)))
        selection_changed=getattr(self,"focus_key",None)!=k
        self.focus_key=k
        with QSignalBlocker(self.bar):
            if (self.bar.minimum(),self.bar.maximum())!=(lo,hi): self.bar.setRange(lo,hi)
            if selection_changed or (not self.bar.isSliderDown() and not pending): self.bar.setValue(max(lo,min(hi,val)))
        msg=f"Solicitado: {self.bar.value()} | "+("aguardando confirmacao" if pending else f"confirmado: {val}") if editable else "Somente leitura (campo protegido, sincronizando ou desconectado)."
        if self.edit_status.text()!=msg: self.edit_status.setText(msg)
        msg=f"{label(k,self.meta)}: {val} | {src} | {delay:.2f} ms (se push)"
        if self.focusval.text()!=msg: self.focusval.setText(msg)
    def tick(self):
        dirty,logs,count,coalesced,rtt,status,meta=self.box.take()
        self.meta=meta
        alive=bool(self.session and self.session.is_alive())
        ota=bool(self.ota_thread and self.ota_thread.is_alive())
        self.conn.setText('Desconectar' if alive else 'Conectar'); self.conn.setEnabled(not ota and not (alive and self.session.busy)); self.sync.setEnabled(self.ready())
        ready=self.ready() and not ota
        self.model_label.setText(meta.get('model','Identificando controlador') if alive else 'Nenhum controlador')
        fw_version=meta.get('version','—')
        if meta.get('release'):
            fw_version=('Live Mode 1.0 (IN.02.3)' if 'IN023' in fw_version else 'FMini-1 '+meta['release'] if not meta.get('remote') else fw_version)
        self.fw_status.setText('Firmware: '+fw_version)
        self.choose_fw.setEnabled(not ota and not (alive and self.session.busy)); self.flash_btn.setEnabled(not ota and not (alive and self.session.busy) and self.firmware is not None)
        self.resume_btn.setEnabled(not ota and not alive and self.firmware is not None)
        self.backup_btn.setEnabled(not ota and self.backup_ready()); self.restore_btn.setEnabled(ready)
        while not self.ota_events.empty():
            msg,n=self.ota_events.get_nowait(); self.operation.setText(msg); self.progress_bar.setValue(max(0,n))
        if alive and self.session.busy and 'operation' in meta:
            msg,n=meta['operation']; self.operation.setText(msg); self.progress_bar.setValue(n)
        if self.session and self.session.job_result is not None and not self.session.busy:
            ok,result=self.session.job_result; self.session.job_result=None
            if ok and isinstance(result,tuple):
                result,name=result
                if name is not None:self.panel.name_edit.setText(name); self.name_edited=True
            if not ok:self.flash_pending=None
            if ok and str(result).startswith('Preset salvo'):self.name_edited=False; self.name_slot=None; self.backup_done=False
            if ok and str(result).startswith('Backup completo'):self.backup_done=True
            if ok and str(result).startswith('Restauração'):self.backup_done=False; self.name_slot=None
            self.operation.setText(str(result)); self.progress_bar.setValue(100 if ok else 0)
            if not ok:QMessageBox.warning(self,'FMini',str(result))
            elif str(result).startswith(('Preset salvo','Importado','Preset exportado')): QMessageBox.information(self,'FMini',str(result))
        slot=meta.get('active_slot') if alive else None
        if slot!=self.name_slot:
            self.name_slot=slot; self.name_edited=False; self.saved_name=meta.get('preset_name','') if slot is not None else ''
            self.panel.name_edit.setText(self.saved_name)
        elif not self.name_edited and alive and self.panel.name_edit.text()!=meta.get('preset_name',''):
            self.panel.name_edit.setText(meta.get('preset_name',''))
        valid=ready and isinstance(slot,int) and slot>=0
        self.panel.slot_select.setEnabled(ready); self.panel.name_edit.setEnabled(valid); self.panel.save_button.setEnabled(valid); self.panel.upload_button.setEnabled(valid); self.panel.export_button.setEnabled(valid)
        if not self.panel.slot_select.view().isVisible():
            with QSignalBlocker(self.panel.slot_select):self.panel.slot_select.setCurrentIndex(slot+1 if isinstance(slot,int) and slot>=0 else 0)
        self.panel.dirty_label.setText('*' if alive and (self.name_edited or self.dirty()) else '')
        state_text=status+" | "+meta.get("version","")
        if self.status.text()!=state_text: self.status.setText(state_text)
        if status.startswith("Erro:"):
            public="●  Falha de comunicação"
            color="#e7a48a"
        elif alive and self.session.ready and self.session.reload_at is None and not self.session.sync.is_set() and not self.session.stop.is_set() and not self.session.busy:
            public="●  Conectado"
            color="#a5d99c"
        elif alive and self.session.connected and meta.get("update_only"):
            public="●  Conectado (atualização)"
            color="#a5d99c"
        elif alive:
            public="●  Sincronizando..." if self.session.ready else "●  Conectando..."
            color="#e4cc8e"
        else:
            public="●  Desconectado"
            color="#b5b9b2"
        if self.public_status.text()!=public:
            self.public_status.setText(public)
            self.public_status.setStyleSheet("color:"+color+";font-weight:700;")
        now=time.perf_counter()
        if dirty:
            self.table.setUpdatesEnabled(False)
            new_rows=False
            for k,(value,source,stamp) in sorted(dirty.items()):
                delay=(now-stamp)*1000
                is_push=source.startswith("Push")
                if is_push:
                    self.timings.append(delay)
                    self.samples.append((time.strftime("%Y-%m-%d %H:%M:%S"),k[0],k[1],label(k,meta),value,source,round(delay,3)))
                self.display_values[k]=(value,source,delay)
                if k not in self.rows:
                    new_rows=True
                    row=self.table.rowCount(); self.table.insertRow(row); self.rows[k]=row
                    for j,txt in enumerate([f"{k[0]}{k[1]}",label(k,meta),"","",""]):
                        self.table.setItem(row,j,QTableWidgetItem(txt))
                    self.focus.addItem(f"{k[0]}{k[1]} - {label(k,meta)}",k)
                row=self.rows[k]
                for j,txt in [(2,str(value)),(3,source),(4,f"{delay:.2f}" if is_push else "--")]:
                    self.table.item(row,j).setText(txt)
            self.table.setUpdatesEnabled(True)
            if new_rows: self.filter_rows()
        self.panel.refresh(meta,self.display_values,self.session,status)
        if self.diagnostics.isVisible() and self.diag_tabs.currentIndex()==1:
            self.update_focus()
        for line in logs: self.log.appendPlainText(line)
        if now-self.last_metrics<.25: return
        self.last_metrics=now
        rtttext=f"cmd {rtt[0]}: {rtt[1]:.1f} ms" if rtt else "--"
        times=sorted(self.timings)
        p95=f"{times[int(.95*(len(times)-1))]:.1f}" if times else "--"
        self.metrics.setText(f"WATCH: {meta.get('watch','--')} | Push: {count} | Agrupados: {coalesced} | RTT {rtttext} | Callback > GUI p95: {p95} ms")
        self.raw.setText(f"MIDI comum: {meta.get('raw_count',0)} | Ultima mensagem: {meta.get('last_raw','--')}")
    def save_csv(self):
        name,_=QFileDialog.getSaveFileName(self,"Exportar diagnostico","FMini-diagnostico.csv","CSV (*.csv)")
        if not name:return
        try:
            with open(name,"w",newline="",encoding="utf-8-sig") as f:
                writer=csv.writer(f,delimiter=";")
                writer.writerow(["hora","grupo","id","parametro","valor","origem","callback_ate_gui_ms"])
                writer.writerows(self.samples)
            with open(name+".log.txt","w",encoding="utf-8") as f:
                f.write(self.status.text()+"\n"+self.metrics.text()+"\n"+self.log.toPlainText())
        except OSError as ex: QMessageBox.warning(self,"Exportacao",str(ex))
    def closeEvent(self,event):
        if (self.ota_thread and self.ota_thread.is_alive()) or (self.session and self.session.busy):
            QMessageBox.warning(self,'FMini','Aguarde a operação terminar antes de fechar.'); event.ignore(); return
        self.disconnect()
        if self.session and self.session.is_alive(): self.session.join(timeout=2.5)
        event.accept()
def main():
    # Stable Windows taskbar identity, including when launched via TESTAR.bat.
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("IvanderNogueira.FMini.LiveMode")
    app=QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "assets" / "LiveMode.ico")))
    app.setStyle("Fusion")
    app.setStyleSheet("""
QWidget {background:#171a1b;color:#e9e7de;font-size:11px;}
QLabel#title {font-size:20px;font-weight:700;color:#e3dfcd;}
QLineEdit {background:#101815;border:1px solid #596758;border-radius:3px;color:#a5d99c;padding:4px;}
QPushButton,QComboBox {background:#292e30;border:1px solid #535957;border-radius:3px;padding:4px;}
QPushButton:hover,QComboBox:hover {border-color:#99b887;}
QPushButton:disabled {color:#788489;}
QHeaderView::section {background:#303536;color:#e8ecee;padding:6px;}
QTableWidget,QPlainTextEdit {background:#111415;gridline-color:#333938;}
QTabWidget::pane {border:1px solid #414745;}
QTabBar::tab {padding:5px 9px;background:#252a2a;color:#bdbfb7;border:1px solid #393f3d;}
QTabBar::tab:selected {color:#f6eed5;background:#3a403c;border-bottom:2px solid #89ae79;}
QFrame#rack {background:#111414;border:1px solid #51554d;border-radius:5px;}
QFrame#woodRail {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #382316,stop:.2 #684226,stop:.45 #916139,stop:.75 #57371f,stop:1 #291a11);border:1px solid #493222;}
QWidget#rackCenter,QWidget#bankPage {background:#202425;}
QFrame#module {background:#272b2c;border:1px solid #78796e;border-radius:3px;}
QLabel#sectionTitle {background:#d8d3be;color:#242624;font-weight:700;font-size:10px;padding:2px;border-radius:1px;}
QLabel#knobName {background:transparent;color:#eee9d9;font-size:10px;font-weight:700;}
QLabel#knobValue {background:#101715;border:1px solid #4b5148;border-radius:2px;color:#c2d9ad;font-family:Consolas;font-size:10px;padding:1px;}
QLabel#knobValue[state="pending"] {color:#ffc36b;}
QLabel#knobValue[state="off"] {color:#7f8981;}
QLabel#lcd {background:#101815;border:1px solid #596758;border-radius:3px;font-family:Consolas;font-size:11px;color:#a5d99c;padding:4px;}
QLabel#panelCaption {background:transparent;color:#d7d2be;font-weight:700;font-size:12px;}
QLabel#panelState {background:transparent;color:#a5d99c;font-size:12px;font-weight:700;}
QLabel#hint {background:transparent;color:#a0a69e;font-size:11px;}
QLabel#footerMark {background:transparent;border:none;}
QScrollArea {background:#202425;}
QPushButton#switch {background:#181c1c;color:#bdbfb7;border:1px solid #59605b;padding:3px;font-size:10px;font-weight:700;}
QPushButton#switch:checked {background:#334b32;color:#d2f4bd;border-color:#9bc481;}
QPushButton#switch:disabled {color:#767a77;border-color:#454946;}
QComboBox#selector {font-size:10px;padding:2px;min-height:14px;}

""")
    w=Window(); w.show()
    sys.exit(app.exec())
if __name__=="__main__": main()
