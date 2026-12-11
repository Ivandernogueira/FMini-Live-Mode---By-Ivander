"""Panel mapping and UI update tests. No Qt or MIDI hardware needed."""
import ast
from pathlib import Path
import unittest
from panel_spec import BANKS, CHOICES, SWITCHES, RANGES, WAVES, VOICES, UNAVAILABLE, resolve, knob_text, dial_values, PARAM_BUTTONS
from protocol import edit_keys,B_EDIT,SWITCH_BITS,switch_value

# Test actual cell methods with signal-blocking stubs (no GUI runtime required).
class QWidget: pass
class QSignalBlocker:
    def __init__(self,d): self.d=d
    def __enter__(self): self.d.blocked=True
    def __exit__(self,*args): self.d.blocked=False
tree=ast.parse(Path(__file__).with_name("panel.py").read_text(encoding="utf-8"))
nodes=[n for n in tree.body if isinstance(n,ast.ClassDef) and n.name in ("KnobCell","ChoiceCell","SwitchCell")]
exec(compile(ast.Module(body=nodes,type_ignores=[]),"panel.py","exec"))
class Dial:
    def __init__(self,change):
        self.enabled=False; self.down=False; self.blocked=False
        self.lo=0; self.hi=127; self.v=0; self.change=change
    def isEnabled(self): return self.enabled
    def setEnabled(self,b): self.enabled=b
    def cancel_drag(self): self.down=False
    def isSliderDown(self): return self.down
    def minimum(self): return self.lo
    def maximum(self): return self.hi
    def value(self): return self.v
    def setRange(self,lo,hi): self.lo=lo; self.hi=hi
    def setValue(self,v):
        self.v=v
        if not self.blocked: self.change(v)
class Session:
    def __init__(self): self.pending=False
    def waiting(self,k): return self.pending
class PanelTests(unittest.TestCase):
    def setUp(self):
        self.meta={"pe":40,"pc":60,"gc":28,"limits":{("P",40):(0,127)}}
        self.calls=[]; self.readout=None; self.session=Session()
        self.cell=object.__new__(KnobCell)
        self.cell.scope="E"; self.cell.index=0; self.cell.key=None
        self.cell.dial=Dial(self.cell.changed)
        self.cell.on_edit=lambda k,v: self.calls.append((k,v)) or True
        self.cell.show_readout=lambda text,state: setattr(self,"readout",(text,state))
    def refresh(self,v,ready=True):
        self.cell.refresh(self.meta,{("P",40):(v,"Push 23",0)},self.session,ready)
    def test_all_panel_ids_are_authorized_and_unique(self):
        keys=[resolve(s,i,self.meta) for _,groups in BANKS for _,entries in groups for s,i,_ in entries]+[("P",0),("X",2)]
        choice_keys=[(s,i) for entries in CHOICES.values() for s,i,_,_ in entries]
        switch_keys=[("S",i) for entries in SWITCHES.values() for i,_,_,_ in entries]
        permitted={("X",2)}|set(edit_keys(self.meta))|{("B",i) for i in B_EDIT}|{("S",i) for i in SWITCH_BITS}|{("R",0)}
        self.assertEqual(set(keys+choice_keys+switch_keys+[(s,i) for entries in PARAM_BUTTONS.values() for s,i,*_ in entries]),permitted)
        self.assertEqual(len(keys+choice_keys),len(set(keys+choice_keys)))
        self.assertEqual(len(set(keys+choice_keys+switch_keys+[(s,i) for entries in PARAM_BUTTONS.values() for s,i,*_ in entries])),63)
        self.assertEqual(len(switch_keys),11) # FILTER and CONTROLLERS share MOD FLT.
    def test_filter_release_has_no_false_protocol_binding(self):
        controls=dict(BANKS[0][1])["FILTER CONTOUR"]
        self.assertEqual([n for s,i,n in controls],["ATTACK","DECAY","SUSTAIN","RELEASE"])
        self.assertEqual(controls[-1],("R",0,"RELEASE"))
        self.assertNotIn(("P",self.meta["pe"]+6),edit_keys(self.meta))
    def test_footer_and_diagnostics_structure(self):
        panel_source=Path(__file__).with_name("panel.py").read_text(encoding="utf-8")
        main_source=Path(__file__).with_name("manager.py").read_text(encoding="utf-8")
        self.assertIn('QLabel("SHIFT para ajuste fino")',panel_source)
        self.assertNotIn("self.state",panel_source)
        self.assertIn('dv.addWidget(self.metrics)',main_source)
        self.assertNotIn('v.addWidget(self.metrics)',main_source.replace("dv.addWidget","diagnostic.addWidget"))
        self.assertIn('QKeySequence("Ctrl+Shift+D")',main_source)
    def test_footer_has_no_frame(self):
        panel_source=Path(__file__).with_name("panel.py").read_text(encoding="utf-8")
        main_source=Path(__file__).with_name("manager.py").read_text(encoding="utf-8")
        self.assertNotIn("rackFooter",panel_source+main_source)
        self.assertIn("col.addLayout(fl)",panel_source)
        self.assertIn("fl.setContentsMargins(0,0,0,0)",panel_source)
    def test_choice_names_and_mappings(self):
        self.assertEqual(RANGES,("LO","32'","16'","8'","4'","2'"))
        self.assertEqual(WAVES,("TRI","SHARK","SAW","SQR","PLS W","PLS N","SIN"))
        self.assertEqual(VOICES,("POLY","MONO","LEGATO","UNISON"))
        self.assertEqual([i for s,i,n,o in CHOICES["OSCILLATOR BANK"]],list(range(6)))
    def test_engine_offset_is_dynamic(self):
        self.assertIsNone(resolve("E",0,{}))
        self.assertIsNone(resolve("E",5,{"pe":59,"pc":60}))
        self.assertEqual(resolve("E",5,{"pe":103,"pc":111}),("P",108))
    def test_physical_update_never_writes(self):
        self.refresh(77)
        self.assertEqual(self.cell.dial.value(),77)
        self.assertEqual(self.calls,[])
        self.assertEqual(self.readout,("77","on"))
    def test_virtual_knob_writes_only_its_key(self):
        self.refresh(77)
        self.cell.dial.setValue(91)
        self.assertEqual(self.calls,[(("P",40),91)])
        self.assertEqual(self.readout,("91 ...","pending"))
    def test_pending_value_is_not_overwritten(self):
        self.refresh(77); self.cell.dial.setValue(91); self.session.pending=True
        self.refresh(78)
        self.assertEqual(self.cell.dial.value(),91)
        self.session.pending=False; self.refresh(92)
        self.assertEqual(self.cell.dial.value(),92)
        self.assertEqual(len(self.calls),1)
    def test_disconnect_blocks_edit_and_cancels_drag(self):
        self.refresh(77); self.cell.dial.down=True
        self.refresh(80,False)
        self.assertFalse(self.cell.dial.isEnabled())
        self.assertFalse(self.cell.dial.down)
        self.cell.changed(100)
        self.assertEqual(self.calls,[])
class ComboStub:
    def __init__(self,change):
        self.items=[]; self.idx=-1; self.enabled=False; self.blocked=False; self.change=change
    def clear(self): self.items=[]; self.idx=-1
    def addItem(self,name,value): self.items.append((name,value))
    def isEnabled(self): return self.enabled
    def setEnabled(self,b): self.enabled=b
    def findData(self,v): return next((i for i,(_,x) in enumerate(self.items) if x==v),-1)
    def currentIndex(self): return self.idx
    def currentData(self): return self.items[self.idx][1] if self.idx>=0 else None
    def setCurrentIndex(self,i):
        self.idx=i
        if not self.blocked: self.change(i)
class ButtonStub:
    def __init__(self,change):
        self.enabled=False; self.checked=False; self.blocked=False; self.label=""; self.change=change
    def isEnabled(self): return self.enabled
    def setEnabled(self,b): self.enabled=b
    def isChecked(self): return self.checked
    def setChecked(self,b): self.checked=b
    def click(self,b): self.checked=b; self.change(b)
    def text(self): return self.label
    def setText(self,text): self.label=text
class SelectorTests(unittest.TestCase):
    def test_wave_sync_without_echo(self):
        calls=[]; s=Session(); c=object.__new__(ChoiceCell)
        c.key=("B",3); c.options=WAVES; c._options=None
        c.on_edit=lambda k,v: calls.append((k,v))
        c.combo=ComboStub(c.changed)
        m={"limits":{c.key:(0,6)}}
        c.refresh(m,{c.key:(2,"Push",0)},s,True)
        self.assertEqual(c.combo.currentData(),2); self.assertEqual(calls,[])
        c.combo.setCurrentIndex(c.combo.findData(6))
        self.assertEqual(calls,[(c.key,6)])
        s.pending=True
        c.refresh(m,{c.key:(2,"Push",0)},s,True)
        self.assertEqual(c.combo.currentData(),6)
        s.pending=False
        c.refresh(m,{c.key:(6,"Push",0)},s,True)
        self.assertEqual(len(calls),1)
        c.refresh(m,{c.key:(6,"Push",0)},s,False)
        self.assertFalse(c.combo.isEnabled())
    def test_switch_sync_without_echo(self):
        calls=[]; s=Session(); c=object.__new__(SwitchCell)
        c.key=("S",7); c.name="GLIDE"; c.off="OFF"; c.on="ON"
        c.on_edit=lambda k,v: calls.append((k,v)); c.button=ButtonStub(c.changed)
        m={"limits":{c.key:(0,1)}}
        c.refresh(m,{("B",13):(5,"Push",0)},s,True)
        self.assertTrue(c.button.isChecked()); self.assertEqual(calls,[])
        c.button.click(False)
        self.assertEqual(calls,[(c.key,0)])
        s.pending=True
        c.refresh(m,{("B",13):(5,"Push",0)},s,True)
        self.assertFalse(c.button.isChecked()); self.assertTrue(c.button.text().endswith("*"))
        s.pending=False
        c.refresh(m,{("B",13):(4,"Push",0)},s,True)
        self.assertEqual(c.button.text(),"GLIDE  OFF"); self.assertEqual(len(calls),1)
        c.refresh(m,{("B",13):(4,"Push",0)},s,False)
        self.assertFalse(c.button.isEnabled())
if __name__=="__main__": unittest.main()
