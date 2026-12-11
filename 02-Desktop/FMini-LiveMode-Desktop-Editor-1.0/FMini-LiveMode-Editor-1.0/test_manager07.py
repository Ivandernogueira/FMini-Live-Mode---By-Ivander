import unittest, tempfile, json, time, struct
from pathlib import Path
from unittest.mock import patch as mock
from presets import *
import updater
from test_worker import Session

R=bytes([1,4])+b'INIT'+bytes([2,32])+bytes(32)+bytes([3,28])+bytes(28)+bytes([4,18])+bytes(18)+bytes([5,5])+bytes(5)
def rec_reply(i,r=R):return [*slot_args(i),0,len(r)&127,len(r)>>7,*[x for b in r for x in (b&15,b>>4)]]
class PresetTests(unittest.TestCase):
    def setUp(self):
        self.s=Session(Mailbox(),('in','out')); self.s.ready=True; self.s.m={'engine':0,'pe':40}; self.s.limits={('P',0):(0,127)}
    def test_names(self):
        self.assertEqual(clean_name('  timbré  '),'TIMBRE')
        for x in ('','1234567890123','@'):
            with self.assertRaises(ValueError):clean_name(x)
    def test_all_records(self):
        self.assertEqual(decode_record(rec_reply(199),199),R)
        self.assertEqual(read_backup(backup_object([R]*200)),[R]*200)
        with self.assertRaises(ValueError):decode_record(rec_reply(2),1)
        with self.assertRaises(ValueError):decode_record(rec_reply(2)[:-1],2)
        with self.assertRaises(ValueError):read_backup(backup_object([R]*200)|{'slots':[]})
    def test_save_guard(self):
        calls=[]
        def req(cmd,args,*rest): calls.append((cmd,args)); return [0,0,2,0,85]
        self.s.req=req
        with self.assertRaises(ValueError):self.s.do_job('save',(3,'TEST'))
        self.assertEqual(calls,[(REMOTE,[0])])
    def test_save_confirmed(self):
        calls=[]; self.s.snapshot=lambda:None
        def ps(force=False): self.s.active_name='TEST'
        self.s.preset_state=ps
        def req(cmd,args,*rest):
            calls.append((cmd,args)); return [0,0,71,1,85] if args==[0] else [1,0,71,1,85]
        self.s.req=req
        self.assertEqual(self.s.do_job('save',(199,'test')),'Preset salvo: TEST')
        self.assertEqual(calls[1],(REMOTE,[1,71,1,*b'TEST']))
    def test_master_confirmed(self):
        self.s.req=lambda cmd,args:[2,0,0,0,72]
        self.s.write_edit(('X',2),72); self.assertEqual(self.s.box.values[('X',2)][0],72)
    def test_backup_and_verify(self):
        calls=[]
        def req(cmd,args,*rest):calls.append(args);return rec_reply(args[0]|args[1]<<7)
        self.s.req=req
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'backup.bkp'; self.s.do_job('backup',(path,))
            self.assertEqual(len(calls),200); self.assertEqual(read_backup(json.loads(path.read_text(encoding="utf-8"))),[R]*200)
            self.s.do_job('verify_backup',()); self.assertEqual(len(calls),400)
            self.s.req=lambda cmd,args,*rest:rec_reply(args[0]|args[1]<<7,R.replace(b'INIT',b'TEST'))
            with self.assertRaises(ValueError):self.s.do_job('verify_backup',())
            self.assertIsNone(self.s.backup_records)
    def test_restore_denied_never_writes(self):
        calls=[]
        def req(cmd,args,*rest):calls.append((cmd,args));return {0:[0,0,1],1:[1,0,3],2:[2,0,0]}[args[0]]
        self.s.req=req
        with mock('time.sleep'),self.assertRaises(ValueError):self.s.do_job('restore',([R]*200,))
        self.assertEqual(calls,[(RESTORE,[0]),(RESTORE,[1]),(RESTORE,[2])])
    def test_restore_200(self):
        writes=[]; self.s.snapshot=lambda:None; self.s.preset_state=lambda force=False:None
        def req(cmd,args,*rest):
            if cmd==RESTORE:return {0:[0,0,1],1:[1,0,2],2:[2,0,0]}[args[0]]
            self.assertEqual(cmd,RPUT); frame(cmd,args); writes.append(args[:2]);return args[:2]+[0]
        self.s.req=req
        with mock('time.sleep'): self.s.do_job('restore',([R]*200,))
        self.assertEqual(writes,[slot_args(i) for i in range(200)])
    def test_import_validation(self):
        o={'fmini1':1,'name':'BASS','patch':[0]*32,'p':[100]*48,'g':{'1':99}}
        name,data,vals=import_sound(o,self.s.m,self.s.limits); self.assertEqual((name,vals),('BASS',{('P',0):100}))
        o['p'][0]=128
        with self.assertRaises(ValueError):import_sound(o,self.s.m,self.s.limits)
    def setup_export(self):
        self.s.m.update(pc=48,gc=2,extras=True,frel=True)
        self.s.limits.update({('P',40):(0,127),('R',0):(0,127)})
        self.calls=[]; self.params=[0]*48; self.params[0]=97; self.params[40]=78
        self.patch=[0]*32; self.patch[8]=101; self.patch[12]=5; self.release=91
        def req(cmd,args,*rest):
            self.calls.append((cmd,args))
            if cmd==REMOTE:return [0,0,7,0,66]
            if cmd==DUMP:return [0,7]+[b for v in self.params+[88,99] for b in encode14(v)]
            if cmd==PATCH:return [0,0,0]+self.patch+[0,0,5]
            if cmd==FREL:return [0,0,self.release]
            raise AssertionError('Unexpected write '+str(cmd))
        self.s.req=req
    def test_export_roundtrip_live_readonly(self):
        self.setup_export()
        self.s.baseline={'original':1}; self.s.backup_records=[R]*200
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'timbre.json'
            self.assertEqual(self.s.do_job('export',(7,'NEW BASS',path)),'Preset exportado: timbre.json')
            o=json.loads(path.read_text(encoding="utf-8")); name,b,vals=import_sound(o,self.s.m,self.s.limits)
            self.assertEqual((name,b),('NEW BASS',self.patch))
            self.assertEqual(vals,{('P',0):97,('P',40):78,('R',0):91})
            self.assertEqual(o['p'],self.params); self.assertEqual(o['g'],{}); self.assertEqual(o['oct'],1)
            self.assertEqual([cmd for cmd,args in self.calls],[REMOTE,DUMP,PATCH,FREL,REMOTE,DUMP,PATCH,FREL,REMOTE])
            self.assertEqual(self.s.baseline,{'original':1}); self.assertEqual(self.s.backup_records,[R]*200)
    def test_export_changed_slot_does_not_replace(self):
        self.setup_export(); original=self.s.req
        def req(cmd,args,*rest):
            if cmd==REMOTE and self.calls:return [0,0,8,0,66]
            return original(cmd,args,*rest)
        self.s.req=req
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'timbre.json'; path.write_text('previous', encoding='utf-8')
            with self.assertRaises(ValueError):self.s.do_job('export',(7,'BASS',path))
            self.assertEqual(path.read_text(encoding="utf-8"),'previous')
    def test_export_changed_sound_does_not_write(self):
        self.setup_export(); original=self.s.req
        def req(cmd,args,*rest):
            if cmd==FREL and any(c==FREL for c,a in self.calls):self.release=92
            return original(cmd,args,*rest)
        self.s.req=req
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'timbre.json'
            with self.assertRaises(ValueError):self.s.do_job('export',(7,'BASS',path))
            self.assertFalse(path.exists())
    def test_export_invalid_reply_does_not_write(self):
        self.setup_export(); original=self.s.req
        self.s.req=lambda cmd,args,*rest:[0,1,91] if cmd==FREL else original(cmd,args,*rest)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'timbre.json'
            with self.assertRaises(ValueError):self.s.do_job('export',(7,'BASS',path))
            self.assertFalse(path.exists())
    def test_release_extension_validation(self):
        self.setup_export(); o={'fmini1':1,'name':'BASS','patch':[0]*32,'p':[0]*48,'filter_release':127}
        self.assertEqual(import_sound(o,self.s.m,self.s.limits)[2]['R',0],127)
        for bad in (128,-1,True,'91',None):
            with self.assertRaises(ValueError):import_sound(o|{'filter_release':bad},self.s.m,self.s.limits)
        with self.assertRaises(ValueError):import_sound(o,self.s.m|{'frel':False},self.s.limits)
        del o['filter_release']; self.assertNotIn(('R',0),import_sound(o,self.s.m,self.s.limits)[2])
    def test_atomic_export_failure_keeps_old_file(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'timbre.json'; path.write_text('previous', encoding='utf-8')
            with mock.object(Path,'replace',side_effect=OSError('disk error')),self.assertRaises(OSError):
                write_sound_file(path,{'test':1})
            self.assertEqual(path.read_text(encoding="utf-8"),'previous'); self.assertEqual(list(Path(d).iterdir()),[path])
    def test_frames(self):
        for cmd,args in [(8,[0,71,1]),(85,[71,1]),(87,[0]),(90,[1,71,1,*b'ABC']),(90,[2,100])]:self.assertEqual(frame(cmd,args)[4],cmd)
        for cmd,args in [(8,[0,72,1]),(85,[72,1]),(87,[3]),(90,[2,101]),(90,[1,71,1,33]),(86,[0,0,1,0,16,0])]:
            with self.assertRaises(ValueError):frame(cmd,args)
class OTATests(unittest.TestCase):
    def test_pair(self):self.assertEqual(updater.pairs(['SMK-37 0'],['Microsoft GS Wavetable Synth 0','SMK-37 1']),[('SMK-37 0','SMK-37 1')])
    def test_pack_response(self):
        for n in (1,7,8,512):
            data=bytes(i%256 for i in range(n)); self.assertEqual(updater.unpack7(updater.pack7(data)),data)
            raw=updater.unpack7(updater.response(123,data,1)[1:-1]); self.assertEqual(raw[14:-1],data); self.assertEqual(raw[-1],~sum(raw[6:-1])&255)
    def test_request(self):
        raw=bytes([0,89,48,8,0,0,1])+struct.pack('<I',123)+bytes([0,2,0]); raw+=bytes([~sum(raw[6:])&255]); p=[240,*updater.pack7(raw),247]
        self.assertEqual(updater.request(p),(1,123,512)); self.assertIsNone(updater.request([240,*updater.pack7(raw[:-1]+bytes([raw[-1]^1])),247]))
    def test_invalid_image(self):
        with self.assertRaises(ValueError):updater.validate(bytes(1000))
    def test_identity(self):
        raw=b'\0Y\x11\x1b\0\0'+updater.PRODUCT.encode().ljust(27,b'\0'); raw+=bytes([~sum(raw[6:])&255]); self.assertEqual(updater.identity([240,*updater.pack7(raw),247]),updater.PRODUCT)
if __name__=='__main__':unittest.main()
