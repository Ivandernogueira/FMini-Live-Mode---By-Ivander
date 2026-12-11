"""Worker tests without MIDI hardware or Qt, using the actual Session class."""
import ast
from pathlib import Path
import queue, threading, time, unittest
from protocol import *
from presets import *
from pathlib import Path
import json
tree=ast.parse(Path(__file__).with_name("manager.py").read_text(encoding="utf-8"))
node=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="Session")
exec(compile(ast.Module(body=[node],type_ignores=[]),"manager.py","exec"))
class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.b=Mailbox()
        self.s=Session(self.b,("in","out"))
        self.s.m={"pc":60,"gc":28,"pe":40,"extras":True}
        self.s.limits={("P",40):(0,127),("B",8):(0,127)}
        self.s.ready=True
    def test_latest_only(self):
        for i in range(100): self.assertTrue(self.s.submit(("P",40),i))
        self.assertEqual(self.s.next_edit(),(("P",40),99))
        self.assertTrue(self.s.waiting(("P",40)))
        self.assertIsNone(self.s.next_edit())
        self.assertFalse(self.s.submit(("P",47),1))
    def test_set_confirmation(self):
        calls=[]
        def req(cmd,args):
            calls.append((cmd,args))
            return [0,40,75,64]
        self.s.req=req
        self.s.write_edit(("P",40),75)
        self.assertEqual(calls,[(SET,[0,40,75,64])])
        self.assertEqual(self.b.take()[0][("P",40)][0],75)
        self.s.event(HEADER+[CHANGED,0,40,76,64,247],time.perf_counter())
        self.assertEqual(self.b.take()[0][("P",40)][0],76)
        self.assertEqual(len(calls),1)
    def test_patch_read_modify_verify(self):
        calls=[]; data=list(range(32))
        def req(cmd,args):
            calls.append(cmd)
            if cmd==PATCH: return [0,0,0]+data+[0,0,4]
            if cmd==PUT:
                self.assertEqual(args[:2],[0,0])
                data[:]=args[2:]
                return [0,0,0]
            raise AssertionError(cmd)
        self.s.req=req
        self.s.write_edit(("B",8),99)
        self.assertEqual(calls,[PATCH,PUT,PATCH])
        self.assertEqual(data[:8]+data[9:],list(range(8))+list(range(9,32)))
        self.assertEqual(self.b.take()[0][("B",8)][0],99)
    def test_independent_switches_and_glide_pair(self):
        self.s.limits.update(SWITCH_LIMITS)
        self.s.limits.update(B_LIMITS)
        self.s.glide_limits=(0,127)
        self.assertTrue(self.s.submit(("S",0),1))
        self.assertTrue(self.s.submit(("S",1),1))
        self.assertTrue(self.s.submit(("S",0),0))
        self.assertEqual(self.s.next_edit(),(("S",0),0))
        self.assertEqual(self.s.next_edit(),(("S",1),1))
        data=[0]*32
        data[12]=64; data[13]=4; data[17]=55
        calls=[]; live=[]
        def req(cmd,args):
            calls.append((cmd,args))
            if cmd==PATCH: return [0,0,0]+data+[0,0,4]
            if cmd==PUT: data[:]=args[2:]; return [0,0,0]
            if cmd==SET:
                self.assertEqual(args[:2],[0,38])
                live.append(val14(args,2))
                return args
            raise AssertionError(cmd)
        self.s.req=req
        self.s.write_edit(("S",0),1)
        self.s.write_edit(("S",1),1)
        self.assertEqual(data[12],67)
        self.s.write_edit(("S",7),1)
        self.s.write_edit(("B",17),90)
        self.s.write_edit(("S",7),0)
        self.assertEqual(data[13],4)
        self.assertEqual(data[17],90)
        self.assertEqual(live,[55,90,0])
        self.s.write_edit(("B",17),22)
        self.assertEqual(live[-1],0)
        self.assertEqual(data[17],22)
        self.assertFalse(self.s.submit(("P",38),1))
    def test_frel_confirmation_no_echo(self):
        self.s.m["frel"]=True
        self.s.limits[("R",0)]=(0,127)
        calls=[]
        def req(cmd,args):
            calls.append((cmd,args))
            return [1,0,88]
        self.s.req=req
        self.s.write_edit(("R",0),88)
        self.assertEqual(calls,[(FREL,[1,88])])
        self.assertEqual(self.b.take()[0][("R",0)][0],88)
        self.s.event(HEADER+[FREL_CHANGED,90,247],time.perf_counter())
        self.assertEqual(self.b.take()[0][("R",0)][0],90)
        self.assertEqual(len(calls),1)
    def test_frel_unsupported(self):
        with self.assertRaises(ValueError): self.s.write_edit(("R",0),50)
    def test_reload_discards(self):
        self.s.submit(("P",40),10)
        self.s.event(HEADER+[RELOAD,0,0,0,247],time.perf_counter())
        self.assertIsNone(self.s.next_edit())
        self.assertFalse(self.s.submit(("P",40),10))
if __name__=="__main__": unittest.main()
