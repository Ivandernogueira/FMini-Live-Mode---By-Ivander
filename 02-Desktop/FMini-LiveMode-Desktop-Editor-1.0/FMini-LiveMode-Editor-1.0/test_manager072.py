"""Regression tests for 0.7.2 without physical MIDI or Qt."""
import ast, tempfile, time, unittest, threading, json
from pathlib import Path
from unittest.mock import patch as mock
from types import SimpleNamespace
import updater, test_worker
from protocol import *
from panel_spec import *
from test_worker import Session
import test_panel
from test_panel import SwitchCell, ButtonStub, Session as PanelSession
from test_manager07 import rec_reply, R
from presets import import_sound, read_backup

# Session methods are compiled from the real application by test_worker.
test_worker.updater=updater

def identity_packet(product=updater.PRODUCT):
    raw=b'\0Y\x11\x1b\0\0'+product.encode().ljust(27,b'\0')
    return [240,*updater.pack7(raw+bytes([~sum(raw[6:])&255])),247]

def original_info():
    return list(b'FELUCCA v1.6.1\0')+[1,60,28,16,40]+list(b'FMINI\0')+[1,86,1,4,73,1,2,6,7,71,1,32,72,1,1]

class ArpTests(unittest.TestCase):
    def test_firmware_names(self):
        self.assertEqual([knob_text(('P',17),i) for i in range(15)],'OFF UP DN UPDN RND ORD REPEAT DNUP UP+8 CONV DIVG PINKY THUMB WALK CHORD'.split())
        self.assertEqual([knob_text(('P',18),i) for i in RATE_ORDER], '4BAR 2BAR 1/1 1/2 1/2T 1/4 1/4T 1/8 1/8T 1/16 1/16T 1/32'.split())
    def test_gate(self):
        self.assertEqual([knob_text(('P',20),i) for i in (1,32,64,96,127)],['1%','25%','50%','76%','100%'])
    def test_rate_position_preserves_midi_id(self):
        t=test_panel.PanelTests(); t.setUp(); c=t.cell; c.scope='P'; c.index=18
        m={'limits':{('P',18):(0,11)}}
        c.refresh(m,{('P',18):(9,'Push',0)},t.session,True)
        self.assertEqual(c.dial.value(),0); self.assertEqual(t.readout,('4BAR','on')); self.assertEqual(t.calls,[])
        c.dial.setValue(9); self.assertEqual(t.calls,[(('P',18),2)]); self.assertEqual(t.readout,('1/16 ...','pending'))
    def test_hold_button_no_echo(self):
        c=object.__new__(SwitchCell); c.key=('P',23); c.name='HOLD'; c.on='ON'; c.off='OFF'
        calls=[]; c.on_edit=lambda k,v:calls.append((k,v)); c.button=ButtonStub(c.changed); s=PanelSession(); m={'limits':{c.key:(0,1)}}
        c.refresh(m,{c.key:(1,'Push',0)},s,True); self.assertTrue(c.button.isChecked()); self.assertEqual(calls,[])
        c.button.click(False); self.assertEqual(calls,[(c.key,0)])
        c.refresh(m,{c.key:(0,'Push',0)},s,True); self.assertEqual(c.button.text(),'HOLD  OFF')
    def test_hold_runtime_not_imported_or_dirty(self):
        s=Session(Mailbox(),('in','out')); s.limits={('P',23):(0,1)}; s.box.put(('P',23),1,'Push',0)
        self.assertEqual(s.signature(),{})
        p=[0]*48; p[23]=1
        self.assertEqual(import_sound({'fmini1':1,'name':'ARP','patch':[0]*32,'p':p},{'pe':40},s.limits)[2],{})
    def test_hold_set_and_push(self):
        s=Session(Mailbox(),('in','out')); s.m={'pc':60,'gc':28}; s.limits={('P',23):(0,1)}; calls=[]
        def req(cmd,args):calls.append((cmd,args)); return args
        s.req=req; s.write_edit(('P',23),1)
        self.assertEqual(calls,[(SET,[0,23,*encode14(1)])]); s.event(HEADER+[CHANGED,0,23,*encode14(0),247],time.perf_counter())
        self.assertEqual(s.box.values[('P',23)][0],0)

class MigrationTests(unittest.TestCase):
    def test_original_info(self):
        m=info(original_info()); self.assertFalse(m['remote']); self.assertEqual(m['proto'],4); self.assertTrue(m['extras']); self.assertEqual(m['release'],'2.6.7')
    def test_identity_checksum(self):
        pkt=identity_packet(); self.assertEqual(updater.identity(pkt),updater.PRODUCT)
        raw=updater.unpack7(pkt[1:-1]); bad=raw[:-1]+bytes([raw[-1]^1]); self.assertIsNone(updater.identity([240,*updater.pack7(bad),247]))
    def test_legacy_session_and_backup_without_edit(self):
        s=Session(Mailbox(),('USB MIDI 0','USB MIDI 1')); calls=[]; state={}
        class Port:
            def __init__(self,name):self.name=name; self.open=False
            def get_ports(self):return [self.name]
            def open_port(self,i):self.open=True
            def close_port(self):self.open=False
            def is_port_open(self):return self.open
            def ignore_types(self,**kw):pass
            def set_callback(self,cb):state['cb']=cb
            def send_message(self,msg):
                calls.append(msg)
                if msg==updater.HS: reply=identity_packet()
                elif msg==frame(INFO):reply=HEADER+[INFO,*original_info(),247]
                elif msg[4]==85:reply=HEADER+[85,*rec_reply(msg[5]|msg[6]<<7),247]
                else:raise AssertionError('Unexpected MIDI command '+str(msg))
                state['cb']((reply,0),None)
        with tempfile.TemporaryDirectory() as d, mock.object(test_worker,'rtmidi',SimpleNamespace(MidiIn=lambda:Port('USB MIDI 0'),MidiOut=lambda:Port('USB MIDI 1')),create=True):
            s.start()
            try:
                end=time.monotonic()+2
                while not s.connected and time.monotonic()<end:time.sleep(.005)
                self.assertTrue(s.connected); self.assertFalse(s.ready); self.assertTrue(s.legacy_backup); self.assertFalse(s.submit(('P',23),1)); self.assertFalse(s.enqueue_job('restore',[]))
                path=Path(d)/'test.bkp'; self.assertTrue(s.enqueue_job('backup',path))
                while s.busy and time.monotonic()<end:time.sleep(.005)
                self.assertFalse(s.busy); self.assertTrue(s.job_result[0]); self.assertEqual(read_backup(json.loads(path.read_text(encoding="utf-8"))),[R]*200)
                self.assertEqual(len(calls),202)
            finally:s.stop.set();s.join(2)
        self.assertFalse(s.is_alive()); self.assertFalse(s.connected)
    def test_update_identity_wrong_model(self):
        s=Session(Mailbox(),('in','out')); s.mo=SimpleNamespace(send_message=lambda msg:s.inbox.put((identity_packet('FM-1_900'),0)))
        with self.assertRaises(ValueError):s.probe_update_identity()
    def test_fallback_when_no_editor_protocol(self):
        s=Session(Mailbox(),('in','out')); s.m=None
        def probe():s.stop.set(); return updater.PRODUCT
        s.probe_update_identity=probe; s.update_only(); self.assertTrue(s.connected); self.assertFalse(s.ready); self.assertFalse(s.legacy_backup)
    def test_ota_refuses_wrong_device_before_upgrade(self):
        with mock.object(updater,'find',side_effect=RuntimeError('wrong model')) as find:
            with self.assertRaises(RuntimeError):updater.install(None,b'example',lambda *a:None)
            self.assertEqual(find.call_args.args[1],{updater.PRODUCT})
    def test_port_aliases(self):
        self.assertEqual(updater.pairs(['USB MIDI 0'],['USB MIDI 1']),[('USB MIDI 0','USB MIDI 1')])
    def test_flash_optional_backup_and_cancel(self):
        tree=ast.parse(Path(__file__).with_name('manager.py').read_text(encoding="utf-8"))
        node=next(n for n in next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Window').body if isinstance(n,ast.FunctionDef) and n.name=='flash')
        for choice in ('Continuar atualização','Fazer backup','Cancelar'):
            calls=[]
            class Msg:
                Icon=SimpleNamespace(Warning=1); ButtonRole=SimpleNamespace(ActionRole=1,AcceptRole=2,RejectRole=3)
                def __init__(self,*a): self.buttons={}
                def __getattr__(self,n): return lambda *a:None
                def addButton(self,label,role):
                    b=SimpleNamespace(label=label,setEnabled=lambda b:None); self.buttons[label]=b; return b
                def clickedButton(self): return self.buttons[choice]
            ns={'QMessageBox':Msg};exec(compile(ast.Module(body=[node],type_ignores=[]),'manager.py','exec'),ns)
            w=SimpleNamespace(firmware=b'validated',ota_thread=None,session=None,backup_done=False,backup_ready=lambda:True,backup_presets=lambda:calls.append('backup'),start_flash=lambda img,resume:calls.append((img,resume)))
            ns['flash'](w,False)
            self.assertEqual(calls,{'Continuar atualização':[(b'validated',False)],'Fazer backup':['backup'],'Cancelar':[]}[choice])

if __name__=='__main__':unittest.main()
