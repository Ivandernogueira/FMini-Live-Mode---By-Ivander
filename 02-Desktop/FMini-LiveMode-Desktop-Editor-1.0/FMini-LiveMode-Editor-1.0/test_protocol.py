import unittest
from protocol import *
class ProtocolTests(unittest.TestCase):
    def setUp(self):
        a=list(b"FELUCCA IN0191 IN022\0")+[1,60,28,16,40]+list(b"FMINI\0")+[1,86,1,7]+[90,1,1,89,1,1,73,1,2,6,7,71,1,32,72,1,1]
        self.m=info(a)
    def test_info(self):
        self.assertEqual(self.m["version"],"FELUCCA IN0191 IN022")
        self.assertTrue(self.m["delta"] and self.m["remote"] and self.m["extras"])
    def test_frel_capability_and_frames(self):
        a=list(b"FELUCCA IN0191 IN023\0")+[1,60,28,16,40]+list(b"FMINI\0")+[1,86,1,7]+[91,1,1,90,1,1,89,1,1,73,1,2,6,7,71,1,32,72,1,1]
        m=info(a)
        self.assertTrue(m["frel"] and m["delta"] and m["remote"])
        self.assertFalse(self.m["frel"])
        self.assertEqual(frame(FREL,[0]),HEADER+[92,0,247])
        self.assertEqual(frame(FREL,[1,127]),HEADER+[92,1,127,247])
        for args in ([1],[0,0],[1,128],[2]):
            with self.assertRaises(ValueError): frame(FREL,args)
        self.assertEqual(frel_reply([1,0,73],1),73)
        with self.assertRaises(ValueError): frel_reply([1,2,73],1)
        self.assertEqual(notification(FREL_CHANGED,[73],m),(("R",0),73))
        self.assertIsNone(notification(FREL_CHANGED,[73],self.m))
    def test_frames(self):
        self.assertEqual(frame(WATCH,[5]),[240,125,70,76,22,5,247])
        self.assertEqual(parse([240,125,70,76,91,0,17,64,247]),(91,[0,17,64]))
        self.assertIsNone(parse([176,1,127]))
        for cmd,args in [(3,[2,0,0,64]),(90,[1,0,0]),(83,[0,0]),(27,[1]),(3,[0,0,0,128])]:
            with self.assertRaises(ValueError): frame(cmd,args)
    def test_decode(self):
        self.assertEqual(notification(23,[0,40,123,64],self.m),(("P",40),123))
        self.assertEqual(notification(91,[0,17,55],self.m),(("B",17),55))
        self.assertIsNone(notification(91,[0,32,55],self.m))
        self.assertEqual(patch([0,0,0]+list(range(32))+[0,0,4],self.m)[("X",0)],0)
        self.assertEqual(remote([0,0,71,1,85])[("X",1)],199)
        self.assertEqual(remote([0,2,127,127,85])[("X",1)],-1)
        self.assertEqual(dump([0,0]+[0,64]*88,self.m)[("P",40)],0)
    def test_descriptor_and_set(self):
        key=("P",40)
        a=[0,40,0]+encode14(-10)+encode14(127)+encode14(64)+list(b"CUTOFF")+[0,0]
        d=descriptor(a,key); self.assertEqual((d["lo"],d["hi"]),(-10,127))
        self.assertEqual(set_args(key,123,{key:(-10,127)}),[0,40,123,64])
        self.assertEqual(frame(SET,[0,40,123,64]),HEADER+[3,0,40,123,64,247])
        self.assertEqual(set_reply([0,40,123,64],key),123)
        for k,v in [(("P",47),0),(key,128)]:
            with self.assertRaises(ValueError): set_args(k,v,{key:(-10,127)})
        with self.assertRaises(ValueError): set_reply([0,41,123,64],key)
    def test_patch_edit(self):
        a=[0,0,0]+list(range(32))+[71,1,5]
        args=patch_args(a,("B",8),127)
        self.assertEqual(len(args),34)
        self.assertEqual(args[10],127)
        self.assertEqual(args[:10]+args[11:],[0,0]+list(range(8))+list(range(9,32)))
        self.assertEqual(patch(a,self.m)[("X",0)],1)
        with self.assertRaises(ValueError): patch_args(a,("B",12),127)
        with self.assertRaises(ValueError): frame(PUT,args+[4])
    def test_osc_ranges_and_wave_limits(self):
        a=[0,0,0]+[0]*32
        for idx in range(6):
            hi=5 if idx<3 else 6
            self.assertEqual(patch_args(a,("B",idx),hi)[2+idx],hi)
            with self.assertRaises(ValueError): patch_args(a,("B",idx),hi+1)
    def test_switch_mask_preserves_other_bits(self):
        data=[0]*32; data[12]=127; data[13]=7
        a=[0,0,0]+data
        for i,(byte,mask) in SWITCH_BITS.items():
            changed=patch_args(a,("S",i),0)[2:]
            expect=list(data); expect[byte]&=~mask
            self.assertEqual(changed,expect)
            self.assertEqual(patch_args([0,0,0]+changed,("S",i),1)[2:],data)
            self.assertEqual(switch_value(("S",i),{("B",byte):(changed[byte],"Push 91",1)}),(0,"Push 91",1))
        self.assertIsNone(switch_value(("S",1),{}))
        with self.assertRaises(ValueError): patch_args(a,("S",9),2)
        with self.assertRaises(ValueError): patch_args(a,("B",13),0)
    def test_glide_effective_value(self):
        a=[0,0,0]+[0]*32
        a[20]=92; self.assertEqual(glide_value(a),0)
        a[16]=5; self.assertEqual(glide_value(a),92)
    def test_no_slot_or_engine_write(self):
        self.assertNotIn(("P",47),edit_keys(self.m))
        self.assertNotIn(("G",1),edit_keys(self.m))
    def test_coalescing(self):
        b=Mailbox()
        for i in range(500): b.put(("P",40),i,"Push 23",i)
        b.put(("P",40),0,"Leitura 4",10)
        dirty,_,count,coalesced,*_=b.take()
        self.assertEqual(dirty[("P",40)][0],499)
        self.assertEqual(count,500)
        self.assertEqual(coalesced,499)
        self.assertEqual(b.take()[0],{})
    def test_same_value_freshness(self):
        b=Mailbox(); b.put(("B",1),20,"Push 91",1); b.take()
        b.put(("B",1),20,"Push 91",3)
        b.put(("B",1),19,"Leitura 82",2)
        self.assertEqual(b.take()[0],{})
if __name__=="__main__": unittest.main()
