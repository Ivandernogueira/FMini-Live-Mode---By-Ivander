"""Original hardware-inspired Qt panel. All MIDI writes go through Session.submit."""
import math
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, QRectF, QSize, QSignalBlocker
from PySide6.QtGui import QColor, QPainter, QPen, QBrush, QConicalGradient, QRadialGradient, QPixmap
from PySide6.QtWidgets import (QWidget,QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,
    QLabel,QDial,QTabWidget,QScrollArea,QSizePolicy,QComboBox,QPushButton,QLineEdit)
from panel_spec import BANKS, CHOICES, SWITCHES, UNAVAILABLE, resolve, knob_text, dial_values, PARAM_BUTTONS
from protocol import switch_value

class MetalDial(QDial):
    """Rotary display with vertical drag, arrow keys and focused wheel."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setRange(0,127)
        self.setWrapping(False)
        self.setTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(35,35)
        self.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Fixed)
        self.setToolTip("Arraste para cima/baixo; setas ou roda do mouse com foco.")
        self._origin=None
        self.setEnabled(False)
    def cancel_drag(self):
        self._origin=None
        if self.isSliderDown(): self.setSliderDown(False)
    def sizeHint(self): return QSize(48,48)
    def minimumSizeHint(self): return QSize(35,35)
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.isEnabled():
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._origin=(event.position().y(),self.value())
            self.setSliderDown(True)
            event.accept()
        else:
            super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self._origin is not None and self.isSliderDown():
            y,v=self._origin
            scale=(self.maximum()-self.minimum())/(550 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 135)
            self.setValue(max(self.minimum(),min(self.maximum(),round(v+(y-event.position().y())*scale))))
            event.accept()
        else:
            super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):
        if self._origin is not None and event.button()==Qt.MouseButton.LeftButton:
            self._origin=None
            self.setSliderDown(False)
            event.accept()
        else:
            super().mouseReleaseEvent(event)
    def wheelEvent(self,event):
        if self.hasFocus() and self.isEnabled(): super().wheelEvent(event)
        else: event.ignore()
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s=min(self.width(),self.height())/100.0
        p.translate(self.width()/2,self.height()/2)
        p.scale(s,s)
        enabled=self.isEnabled()
        frac=(self.value()-self.minimum())/max(1,self.maximum()-self.minimum())
        def point(r,deg):
            a=math.radians(deg)
            return QPointF(r*math.cos(a),-r*math.sin(a))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#111415"))
        p.drawEllipse(QRectF(-40,-40,80,80))
        # Physical tick marks around a 270-degree travel.
        for j in range(11):
            angle=225-27*j
            col=QColor("#d2cdbb" if enabled else "#626461")
            p.setPen(QPen(col,1.3 if j%5==0 else .75))
            p.drawLine(point(43 if j%5==0 else 45,angle),point(49,angle))
        arc=QPen(QColor("#7cae79" if enabled else "#454b46"),2.4)
        arc.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(arc); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(-40,-40,80,80),225*16,-int(frac*270*16))
        p.setPen(QPen(QColor("#0b0c0d"),2))
        p.setBrush(QColor("#35383a"))
        p.drawEllipse(QRectF(-34,-34,68,68))
        # Metallic face: original machined-aluminium treatment.
        grad=QConicalGradient(QPointF(-2,-2),35)
        for t,c in [(0,"#7d8285"),(.13,"#e5e6e4"),(.26,"#8b9090"),(.39,"#c6c9c7"),(.52,"#5a5f63"),(.65,"#dadcda"),(.8,"#8b9091"),(1,"#7d8285")]:
            grad.setColorAt(t,QColor(c))
        p.setPen(QPen(QColor("#b0b2ad"),.8))
        p.setBrush(QBrush(grad))
        p.drawEllipse(QRectF(-27,-27,54,54))
        shade=QRadialGradient(QPointF(-7,-9),38)
        shade.setColorAt(0,QColor(255,255,255,32))
        shade.setColorAt(.75,QColor(0,0,0,0))
        shade.setColorAt(1,QColor(0,0,0,135))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(shade))
        p.drawEllipse(QRectF(-27,-27,54,54))
        if not enabled:
            p.setBrush(QColor(0,0,0,95)); p.drawEllipse(QRectF(-35,-35,70,70))
        angle=225-270*frac
        pen=QPen(QColor("#141719"),5); pen.setCapStyle(Qt.PenCapStyle.RoundCap); p.setPen(pen)
        p.drawLine(point(21,angle),point(34,angle))
        pen=QPen(QColor("#f2ead0" if enabled else "#787c78"),2.4); pen.setCapStyle(Qt.PenCapStyle.RoundCap); p.setPen(pen)
        p.drawLine(point(22,angle),point(33,angle))
        if self.hasFocus() and enabled:
            p.setPen(QPen(QColor("#b8a477"),1.1,Qt.PenStyle.DotLine)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(-36,-36,72,72))
        p.end()

class KnobCell(QWidget):
    def __init__(self,scope,index,name,on_edit):
        super().__init__()
        self.scope=scope; self.index=index; self.key=None
        self.on_edit=on_edit
        self.setMinimumWidth(48)
        v=QVBoxLayout(self); v.setContentsMargins(1,2,1,1); v.setSpacing(0)
        self.name=QLabel(name); self.name.setObjectName("knobName"); self.name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.name)
        self.dial=MetalDial(); self.dial.setFixedSize(48,48); v.addWidget(self.dial,0,Qt.AlignmentFlag.AlignHCenter)
        self.readout=QLabel("--"); self.readout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.readout.setObjectName("knobValue")
        v.addWidget(self.readout)
        self.dial.valueChanged.connect(self.changed)
        self._display_state=None
    def changed(self,value):
        if self.key is not None and self.dial.isEnabled():
            order=getattr(self,"order",None)
            raw=order[value] if order is not None else value
            if self.on_edit(self.key,raw): self.show_readout(knob_text(self.key,raw)+" ...","pending")
    def show_readout(self,text,state):
        if self.readout.text()!=text: self.readout.setText(text)
        if self._display_state!=state:
            self._display_state=state
            self.readout.setProperty("state",state)
            self.readout.style().unpolish(self.readout); self.readout.style().polish(self.readout)
    def refresh(self,meta,values,session,ready):
        k=resolve(self.scope,self.index,meta)
        changed=k!=self.key
        self.key=k
        datum=values.get(k)
        lim=meta.get("limits",{}).get(k)
        can=bool(ready and datum is not None and lim is not None)
        if changed or not can: self.dial.cancel_drag()
        if self.dial.isEnabled()!=can: self.dial.setEnabled(can)
        if datum is None or lim is None:
            self.show_readout("--" if datum is None else knob_text(k,datum[0]),"off")
            return
        lo,hi=lim
        self.order=dial_values(k,lo,hi)
        raw=max(lo,min(hi,datum[0]))
        if self.order is not None:
            raw=self.order.index(raw); lo,hi=0,len(self.order)-1
        pending=bool(can and session.waiting(k))
        if changed or not can or (not self.dial.isSliderDown() and not pending):
            value=raw
            if (self.dial.minimum(),self.dial.maximum(),self.dial.value())!=(lo,hi,value):
                with QSignalBlocker(self.dial):
                    self.dial.setRange(lo,hi)
                    self.dial.setValue(value)
        elif (self.dial.minimum(),self.dial.maximum())!=(lo,hi):
            with QSignalBlocker(self.dial): self.dial.setRange(lo,hi)
        if pending or (can and self.dial.isSliderDown()):
            self.show_readout(knob_text(k,self.order[self.dial.value()] if self.order is not None else self.dial.value())+" ...","pending")
        else:
            self.show_readout(knob_text(k,datum[0]),"on" if can else "off")

class ChoiceCell(QWidget):
    def __init__(self,scope,index,name,options,on_edit):
        super().__init__()
        self.key=(scope,index); self.options=options; self.on_edit=on_edit
        self._options=None
        v=QVBoxLayout(self); v.setContentsMargins(1,1,1,1); v.setSpacing(1)
        title=QLabel(name); title.setObjectName("knobName")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter); v.addWidget(title)
        self.combo=QComboBox(); self.combo.setObjectName("selector")
        self.combo.addItem("--",None); self.combo.setEnabled(False)
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(5)
        v.addWidget(self.combo)
        self.combo.currentIndexChanged.connect(self.changed)
    def changed(self,_):
        value=self.combo.currentData()
        if self.combo.isEnabled() and value is not None:
            self.on_edit(self.key,value)
    def refresh(self,meta,values,session,ready):
        lim=meta.get("limits",{}).get(self.key)
        item=values.get(self.key)
        allowed=tuple((name,i) for i,name in enumerate(self.options)
                      if lim is not None and lim[0]<=i<=lim[1])
        if self._options!=allowed:
            self._options=allowed
            with QSignalBlocker(self.combo):
                self.combo.clear()
                self.combo.addItem("--",None)
                for name,i in allowed: self.combo.addItem(name,i)
        can=bool(ready and item is not None and allowed)
        if self.combo.isEnabled()!=can: self.combo.setEnabled(can)
        if not can or not session.waiting(self.key):
            idx=self.combo.findData(item[0]) if item is not None else 0
            idx=max(0,idx)
            if self.combo.currentIndex()!=idx:
                with QSignalBlocker(self.combo): self.combo.setCurrentIndex(idx)

class SwitchCell(QWidget):
    def __init__(self,index,name,off,on,on_edit):
        super().__init__()
        self.key=("S",index); self.name=name; self.off=off; self.on=on; self.on_edit=on_edit
        v=QVBoxLayout(self); v.setContentsMargins(1,1,1,1); v.setSpacing(1)
        self.button=QPushButton(name+"  --")
        self.button.setObjectName("switch"); self.button.setCheckable(True)
        self.button.setEnabled(False); v.addWidget(self.button)
        self.button.clicked.connect(self.changed)
    def changed(self,checked):
        if self.button.isEnabled():
            self.on_edit(self.key,int(checked))
    def refresh(self,meta,values,session,ready):
        item=switch_value(self.key,values) if self.key[0]=="S" else values.get(self.key)
        can=bool(ready and item is not None and self.key in meta.get("limits",{}))
        if self.button.isEnabled()!=can: self.button.setEnabled(can)
        pending=can and session.waiting(self.key)
        if not pending:
            checked=bool(item and item[0])
            if self.button.isChecked()!=checked:
                with QSignalBlocker(self.button): self.button.setChecked(checked)
        text=self.name+"  "+("--" if item is None else self.on if self.button.isChecked() else self.off)
        if pending: text+=" *"
        if self.button.text()!=text: self.button.setText(text)

class ParameterSwitchCell(SwitchCell):
    def __init__(self,scope,index,name,off,on,on_edit):
        super().__init__(index,name,off,on,on_edit)
        self.key=(scope,index)

class SynthPanel(QWidget):
    def __init__(self,on_edit):
        super().__init__()
        self.cells=[]
        root=QVBoxLayout(self); root.setContentsMargins(4,4,4,4); root.setSpacing(3)
        panel=QFrame(); panel.setObjectName("rack")
        root.addWidget(panel,1)
        rack=QHBoxLayout(panel); rack.setContentsMargins(0,0,0,0); rack.setSpacing(0)
        def rail():
            w=QFrame(); w.setObjectName("woodRail"); w.setFixedWidth(7); return w
        rack.addWidget(rail())
        center=QWidget(); center.setObjectName("rackCenter"); rack.addWidget(center,1)
        col=QVBoxLayout(center); col.setContentsMargins(5,5,5,4); col.setSpacing(3)
        header=QHBoxLayout()
        self.slot_select=QComboBox(); self.slot_select.addItem('---',None)
        for i in range(200):self.slot_select.addItem(f'{i:03d}',i)
        self.slot_select.setEnabled(False); header.addWidget(QLabel('PRESET')); header.addWidget(self.slot_select)
        self.name_edit=QLineEdit(); self.name_edit.setMaxLength(12); self.name_edit.setPlaceholderText('Nome do preset'); self.name_edit.setEnabled(False); header.addWidget(self.name_edit,1)
        self.dirty_label=QLabel(''); header.addWidget(self.dirty_label)
        self.save_button=QPushButton(); self.save_button.setToolTip('Salvar preset'); self.save_button.setEnabled(False); header.addWidget(self.save_button)
        self.upload_button=QPushButton(); self.upload_button.setToolTip('Importar preset JSON'); self.upload_button.setEnabled(False); header.addWidget(self.upload_button)
        self.export_button=QPushButton(); self.export_button.setToolTip('Exportar preset atual (JSON)'); self.export_button.setAccessibleName('Exportar preset'); self.export_button.setEnabled(False); header.addWidget(self.export_button)
        self.master=KnobCell('X',2,'MASTER',on_edit); self.cells.append(self.master); header.addWidget(self.master)
        self.preset_volume=KnobCell('P',0,'PRESET VOL',on_edit); self.cells.append(self.preset_volume); header.addWidget(self.preset_volume)
        self.oct=QLabel('OCT --'); self.oct.setObjectName('lcd'); header.addWidget(self.oct)
        col.addLayout(header)
        self.banks=QTabWidget(); self.banks.setObjectName("bankTabs"); col.addWidget(self.banks,1)
        for bank,groups in BANKS:
            scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame)
            page=QWidget(); page.setObjectName("bankPage")
            grid=QGridLayout(page); grid.setContentsMargins(2,3,2,2); grid.setSpacing(4)
            cols=3 if bank=="SINTETIZADOR" else 2
            for i,(name,entries) in enumerate(groups):
                module=QFrame(); module.setObjectName("module")
                mv=QVBoxLayout(module); mv.setContentsMargins(1,1,1,2); mv.setSpacing(2)
                title=QLabel(name); title.setObjectName("sectionTitle"); title.setAlignment(Qt.AlignmentFlag.AlignCenter); mv.addWidget(title)
                row=QHBoxLayout(); row.setContentsMargins(1,1,1,1); row.setSpacing(1)
                for scope,idx,n in entries:
                    cell=KnobCell(scope,idx,n,on_edit)
                    self.cells.append(cell); row.addWidget(cell,1)
                for n,reason in UNAVAILABLE.get(name,()):
                    cell=QWidget()
                    cell.setMinimumWidth(48)
                    cv=QVBoxLayout(cell); cv.setContentsMargins(1,2,1,1); cv.setSpacing(0)
                    title=QLabel(n); title.setObjectName("knobName")
                    title.setAlignment(Qt.AlignmentFlag.AlignCenter); cv.addWidget(title)
                    dial=MetalDial(); dial.setFixedSize(48,48); dial.setEnabled(False)
                    cv.addWidget(dial,0,Qt.AlignmentFlag.AlignHCenter)
                    readout=QLabel("--"); readout.setObjectName("knobValue")
                    readout.setProperty("state","off"); readout.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    cv.addWidget(readout)
                    cell.setToolTip(reason); title.setToolTip(reason); readout.setToolTip(reason)
                    row.addWidget(cell,1)
                # Keep dials at 48px; never enlarge with the window.
                for scope,idx,label,off,on in PARAM_BUTTONS.get(name,()):
                    cell=ParameterSwitchCell(scope,idx,label,off,on,on_edit)
                    self.cells.append(cell); row.addWidget(cell,1)
                row.addStretch(1)
                mv.addLayout(row)
                choices=CHOICES.get(name,())
                if choices:
                    cg=QGridLayout(); cg.setSpacing(2)
                    count=3 if name=="OSCILLATOR BANK" else 1
                    for j,(scope,idx,label,options) in enumerate(choices):
                        cell=ChoiceCell(scope,idx,label,options,on_edit)
                        self.cells.append(cell); cg.addWidget(cell,j//count,j%count)
                    mv.addLayout(cg)
                switches=SWITCHES.get(name,())
                if switches:
                    sg=QGridLayout(); sg.setSpacing(2)
                    count=3 if name=="MIXER" else 2
                    for j,(idx,label,off,on) in enumerate(switches):
                        cell=SwitchCell(idx,label,off,on,on_edit)
                        self.cells.append(cell); sg.addWidget(cell,j//count,j%count)
                    mv.addLayout(sg)
                mv.addStretch(1)
                module.setMinimumHeight(75)
                grid.addWidget(module,i//cols,i%cols)
            for i in range(cols): grid.setColumnStretch(i,1)
            grid.setRowStretch((len(groups)+cols-1)//cols,1)
            scroll.setWidget(page); self.banks.addTab(scroll,bank)
        fl=QHBoxLayout(); fl.setContentsMargins(0,0,0,0); fl.setSpacing(4)
        hint=QLabel("SHIFT para ajuste fino"); hint.setObjectName("hint")
        fl.addWidget(hint); fl.addStretch()
        mark=QLabel(); mark.setObjectName("footerMark"); mark.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
        pix=QPixmap(str(Path(__file__).resolve().parent/"assets"/"fmini-mark.png"))
        if not pix.isNull(): mark.setPixmap(pix.scaled(100,64,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        else: mark.setText("FMini  /  LIVE MODE")
        mark.setToolTip("FMini Live Mode — By Ivander Nogueira")
        fl.addWidget(mark)
        col.addLayout(fl)
        rack.addWidget(rail())
    def refresh(self,meta,values,session,status):
        ready=bool(session and session.is_alive() and session.ready and not session.stop.is_set() and session.reload_at is None and not session.sync.is_set() and not session.busy)
        for cell in self.cells: cell.refresh(meta,values,session,ready)
        def val(k): return values[k][0] if k in values else None
        slot=val(("X",1)); master=val(("X",2)); octv=val(("X",0))
        text="OCT  "+("--" if octv is None else f"{octv:+d}")
        if self.oct.text()!=text:self.oct.setText(text)
