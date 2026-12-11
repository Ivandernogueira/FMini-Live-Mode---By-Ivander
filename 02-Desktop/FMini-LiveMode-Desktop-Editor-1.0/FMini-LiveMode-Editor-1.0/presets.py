"""Preset protocol adapted from FMini-1 (Guilherme Ruppert), GPL-3.0-only."""
import re
import json
import tempfile
from pathlib import Path
import unicodedata
from protocol import *
PRESET,NAMES,REC,RPUT,RESTORE=8,10,85,86,87

def slot_args(slot):
    if type(slot) is not int or not 0<=slot<200: raise ValueError('Preset fora de 000-199')
    return [slot&127,slot>>7]

def clean_name(name):
    name=''.join(c for c in unicodedata.normalize('NFD',name.upper()) if not unicodedata.combining(c)).strip()
    if not re.fullmatch(r'[A-Z0-9 -]{1,12}',name): raise ValueError('Nome: 1 a 12 letras, numeros, espacos ou hifen')
    return name

def record(data):
    if not 0<len(data)<=128: raise ValueError('Registro de preset invalido')
    pos=0; tags={}
    while pos<len(data):
        if pos+2>len(data): raise ValueError('Registro truncado')
        tag,n=data[pos:pos+2]; pos+=2
        if pos+n>len(data) or tag in tags: raise ValueError('Registro invalido')
        tags[tag]=data[pos:pos+n]; pos+=n
    if not 1<=len(tags.get(1,b''))<=12 or any(not 32<=v<=126 for v in tags[1]) or len(tags.get(2,b''))!=32:
        raise ValueError('Nome ou patch invalido')
    return tags

def decode_record(a,slot):
    if len(a)<5 or a[:3]!=slot_args(slot)+[0]: raise ValueError('Leitura recusada')
    n=a[3]|a[4]<<7
    if not 0<n<=128 or len(a)!=5+2*n or any(x>15 for x in a[5:]): raise ValueError('Registro incompleto')
    data=bytes(a[i]|a[i+1]<<4 for i in range(5,len(a),2)); record(data); return data

def backup_object(recs):
    if len(recs)!=200: raise ValueError('Backup incompleto')
    for r in recs: record(r)
    return dict(fmini1bkp=1,protocol=4,slots=[dict(slot=i,rec=r.hex()) for i,r in enumerate(recs)])

def read_backup(o):
    if not isinstance(o,dict) or o.get('fmini1bkp')!=1 or o.get('protocol')!=4: raise ValueError('Formato de backup incompatível')
    slots=o.get('slots')
    if not isinstance(slots,list) or len(slots)!=200: raise ValueError('Backup deve conter 200 presets')
    recs=[]
    for i,x in enumerate(slots):
        if not isinstance(x,dict) or x.get('slot')!=i or not isinstance(x.get('rec'),str) or not re.fullmatch(r'(?:[0-9a-fA-F]{2}){1,128}',x['rec']): raise ValueError('Registro invalido')
        r=bytes.fromhex(x['rec']); record(r); recs.append(r)
    return recs

def export_sound(name,patch_reply,dump_reply,m,limits,release_reply=None):
    """Live sound, in V1.4 JSON format plus an optional IN.02.3 extension."""
    name=clean_name(name)
    data=patch(patch_reply,m)
    values=dump(dump_reply,m)
    if m['pc']!=m['pe']+8: raise ValueError('Layout de parametros incompatível')
    obj=dict(fmini1=1,name=name,patch=[data['B',i] for i in range(32)],
             p=[values['P',i] for i in range(m['pc'])],g={},oct=data.get(('X',0),0))
    if m.get('frel'):
        if release_reply is None: raise ValueError('Release ausente')
        obj['filter_release']=frel_reply(release_reply,0)
    # Verify this file can be read by the same Manager before saving.
    import_sound(obj,m,limits)
    return obj

def write_sound_file(path,obj):
    path=Path(path); tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,
                                         prefix='.'+path.name+'.',suffix='.tmp',delete=False) as f:
            tmp=Path(f.name); json.dump(obj,f,ensure_ascii=False,indent=2); f.write('\n')
        tmp.replace(path)
    finally:
        if tmp is not None: tmp.unlink(missing_ok=True)

def import_sound(o,m,limits):
    if not isinstance(o,dict) or o.get('fmini1')!=1: raise ValueError('Use um preset JSON do Editor V1.4')
    p=o.get('patch'); name=clean_name(o.get('name') or 'MY SOUND')
    if not isinstance(p,list) or len(p)!=32 or any(type(x) is not int or not 0<=x<=127 for x in p): raise ValueError('Patch invalido')
    if any(p[i]>5 for i in range(3)) or any(p[i]>6 for i in range(3,6)): raise ValueError('Oscilador invalido')
    vals={}; source=o.get('p')
    if isinstance(source,list):
        if len(source)<8: raise ValueError('Parametros incompletos')
        for k in limits:
            if k[0]!='P' or k==('P',23): continue
            i=k[1]; j=len(source)-8+i-m['pe'] if i>=m['pe'] else i
            if 0<=j<len(source) and (i>=m['pe'] or j<len(source)-8): vals[k]=source[j]
    elif isinstance(o.get('params'),dict):
        for s,v in o['params'].items():
            i=m['pe']+int(s[1:]) if s.startswith('E') else int(s)
            if i!=23 and ('P',i) in limits: vals['P',i]=v
    else: raise ValueError('Parametros ausentes')
    if 'filter_release' in o:
        key=('R',0)
        if not m.get('frel') or key not in limits: raise ValueError('Este preset requer firmware com Release independente (IN.02.3)')
        vals[key]=o['filter_release']
    for k,v in vals.items():
        if type(v) is not int or not limits[k][0]<=v<=limits[k][1]: raise ValueError('Parametro fora dos limites')
    # No global effects, master, octave, or slot changes from external file.
    return name,p,vals
