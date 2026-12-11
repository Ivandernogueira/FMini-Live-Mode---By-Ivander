"""Panel layout and choices verified against IN.02.2 ui_fmini.c and params.c.
E = engine-relative parameter; S = independent switch bit (protocol.SWITCH_BITS).
"""
BANKS = (
    ("SINTETIZADOR", (
        ("CONTROLLERS", (("B",14,"TUNE"),("B",17,"GLIDE"),("B",15,"MOD MIX"),("P",9,"LFO RATE"))),
        ("OSCILLATOR BANK", (("B",6,"DETUNE 2"),("B",7,"DETUNE 3"))),
        ("MIXER", (("B",8,"OSC 1"),("B",9,"OSC 2"),("B",10,"OSC 3"),("B",11,"NOISE"))),
        ("FILTER", (("E",0,"CUTOFF"),("E",1,"EMPHASIS"),("E",2,"CONTOUR"),("B",16,"KBD CTRL"))),
        ("FILTER CONTOUR", (("E",3,"ATTACK"),("E",4,"DECAY"),("E",5,"SUSTAIN"),("R",0,"RELEASE"))),
        ("AMP ENVELOPE", (("P",1,"ATTACK"),("P",2,"DECAY"),("P",3,"SUSTAIN"),("P",4,"RELEASE"))),
    )),
    ("EFEITOS", (
        ("REVERB", (("P",36,"MIX"),("G",24,"TYPE"),("G",8,"DECAY"),("G",9,"TONE"))),
        ("DELAY", (("P",35,"MIX"),("G",4,"TYPE"),("G",26,"TIME"),("G",5,"FEEDBACK"))),
        ("CHORUS", (("P",34,"MIX"),("G",21,"TYPE"),("G",11,"DEPTH"),("G",10,"RATE"))),
        ("DRIVE", (("P",33,"GAIN"),("G",15,"TYPE"),("G",25,"TONE"),("G",12,"OUTPUT"))),
    )),
    ("ARP / TEMPO", (
        ("ARPEGGIATOR", (("P",17,"MODE"),("P",18,"RATE"),("P",19,"OCTAVES"),("P",20,"GATE"))),
        ("CLOCK", (("G",0,"BPM"),)),
    )),
)
# Release is enabled only after the IN.02.3 capability and value are received.
UNAVAILABLE = {}
RANGES=("LO","32'","16'","8'","4'","2'")
WAVES=("TRI","SHARK","SAW","SQR","PLS W","PLS N","SIN")
VOICES=("POLY","MONO","LEGATO","UNISON")
CHOICES={
    "CONTROLLERS": (("P",37,"MODE",VOICES),),
    "OSCILLATOR BANK": tuple(("B",i,f"OSC {i+1} RANGE",RANGES) for i in range(3))
                    + tuple(("B",i+3,f"OSC {i+1} WAVE",WAVES) for i in range(3)),
}
# Two entries may show the same physical switch (MOD FLT / FILT. MOD).
SWITCHES={
    "CONTROLLERS": ((5,"MOD OSC","OFF","ON"),(6,"MOD FLT","OFF","ON"),
                    (7,"GLIDE","OFF","ON"),(8,"LFO SQR","OFF","ON")),
    "MIXER": ((0,"OSC 1","OFF","ON"),(1,"OSC 2","OFF","ON"),(2,"OSC 3","OFF","ON"),
              (3,"NOISE","OFF","ON"),(4,"NOISE TYPE","WHITE","PINK")),
    "FILTER": ((9,"FILTER TYPE","LP","HP"),(6,"FILT. MOD","OFF","ON")),
}
# Exact stored indices and formatting from IN.02.3 params.c.
ARP_MODES=("OFF","UP","DN","UPDN","RND","ORD","REPEAT","DNUP","UP+8","CONV","DIVG","PINKY","THUMB","WALK","CHORD")
ARP_RATES=("1/4","1/8","1/16","1/32","1/8T","1/16T","1/2","1/1","2BAR","4BAR","1/2T","1/4T")
RATE_ORDER=(9,8,7,6,10,0,11,1,4,2,5,3)
PARAM_BUTTONS={"ARPEGGIATOR": (("P",23,"HOLD","OFF","ON"),)}
def knob_text(key,value):
    names=ARP_MODES if key==("P",17) else ARP_RATES if key==("P",18) else None
    if names is not None and 0<=value<len(names): return names[value]
    if key==("P",20): return str((value*100+63)//127)+"%"
    return str(value)
def dial_values(key,lo,hi):
    return tuple(v for v in RATE_ORDER if lo<=v<=hi) if key==("P",18) and 0<=lo<=hi<len(ARP_RATES) else None

def resolve(scope,index,meta):
    if scope=="E":
        pe=meta.get("pe")
        return ("P",pe+index) if isinstance(pe,int) and 0<=pe+index<meta.get("pc",0) else None
    return (scope,index)
