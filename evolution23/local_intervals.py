"""Anexo de informes. Entorno temporal, mismas decisiones selladas, sin conexión a servicios."""
import datetime as dt
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
import local_watch as w

PIN='2AA756947ED2D4653E3A07C59DDF3F8778D8DC21F6E0E2EB8A8F27E7B7DC19FA'
CONTRACT='1D3EB190FB3A651C2E6815ED7F59C79996965BFE5912CEF49235006F55E979EC'
COMPAT=w.OUT/'comparacion_intervalos'


def digest(p):
    with p.open('rb') as fh:
        return hashlib.file_digest(fh,'sha256').hexdigest().upper()


def require(v,message):
    if not v:raise ValueError(message)


def interval(db,lo,end):
    records=db.execute("select lo,hi,sha,stamp from chunks where lo<=? and hi>? order by lo",(lo,lo)).fetchall()
    require(len(records)==1,'cobertura ausente o ambigua')
    a,b,h,r=records[0]
    require(lo%300000==a%300000==b%300000==0 and a<=lo<lo+300000<=b<=end and b<=r and b-a<=3600000,'bordes del lote')
    return a,b,h,r


def adapt(src):
    # Solo se reemplaza la lectura física de la cinta en una copia con hash de origen fijado.
    start=src.index(" for lo,js in sorted(chunks.items()):")
    stop=src.index(" db.close()",start)
    code=""" slices={}
 for lo,js in sorted(chunks.items()):
  a,b,h,r=interval(db,lo,end)
  slices.setdefault((a,b,h,r),[]).append((lo,js))
 for (low,high,h,r),parts in sorted(slices.items()):
  path=F/'quotes'/f'{low}.npz'
  require(sha(path)==h,'huella')
  signatures[low]=h
  with np.load(path,allow_pickle=False) as pack:
   require(tuple(pack['interval'])==(low,high,r),'intervalo')
   for j in sorted(set.union(*(js for lo,js in parts))):
    a=pack[f'arr_{j}'].astype('i8');a[:,0]+=low
    if not len(a):continue
    require(low<=a[0,0]<=a[-1,0]<high and (np.diff(a[:,0])>=0).all() and (a[:,1]>0).all() and (a[:,2]>=a[:,1]).all(),'cotizaciones')
    for lo,js in parts:
     if j not in js:continue
     left,right=a[:,0].searchsorted([lo,lo+300000])
     rows5=a[left:right]
     if not len(rows5):continue
     b=np.empty((len(rows5),4),'<i4');b[:,0]=rows5[:,0]%D;b[:,1]=j;b[:,2:]=rows5[:,1:];ticks.setdefault(lo//D,[]).append(b)
"""
    # Conservar la prioridad de los instrumentos, incluido si dos ticks coinciden en el tiempo.
    return (src[:start]+code+src[stop:]).replace("str(A.parent)","str(A.parents[1])",1).replace(
        'from bloqueo import','from bordes import interval,require\nfrom bloqueo import',1)


def generate(end,deadline=None):
    import psutil
    root=w.COMP.parent
    check=lambda:require(not any((p/'STOP').exists() for p in (root,w.COMP,w.LIVE)) and
                        psutil.virtual_memory().available>2*2**30 and shutil.disk_usage(root).free>6*2**30,'reserva o parada')
    check()
    require(digest(w.COMP/'sello.json')==PIN and digest(root/'contracts.json')==CONTRACT,'sellos de origen')
    for name,h in w.read(w.COMP/'sello.json')['files'].items():
        require(digest(w.COMP/name)==h.upper(),'cambio en '+name)
    py=w.LIVE.parents[1]/'.venv/Scripts/python.exe'
    with tempfile.TemporaryDirectory(dir=root,prefix='informe_temporal_') as folder:
        dest=Path(folder)
        a=dest/'competicion'
        a.mkdir()
        (dest/'prospective').mkdir()
        shutil.copyfile(root/'contracts.json',dest/'contracts.json')
        shutil.copyfile(w.COMP/'bloqueo.py',a/'bloqueo.py')
        code=Path(__file__).read_text(encoding='utf8')
        (a/'bordes.py').write_text(code[code.index('def require('):code.index('def adapt(')],encoding='utf8')
        (a/'competir.py').write_text(adapt((w.COMP/'competir.py').read_text(encoding='utf8')),encoding='utf8')
        for file in ('forward_audit.csv','forward_days.csv'):
            shutil.copyfile(root/'prospective'/file,dest/'prospective'/file)
        start=time.monotonic()
        for cmd in ([py,'-I','-B',a/'competir.py','start'],[w.COMP/'control.exe','forward'],[py,'-I','-B',a/'competir.py','publish']):
            check()
            budget=12 if deadline is None else min(12,deadline-time.monotonic())
            require(budget>1,'ventana de informe agotada')
            proc=subprocess.run(cmd,cwd=dest,capture_output=True,timeout=budget,creationflags=subprocess.CREATE_NO_WINDOW)
            if proc.returncode:raise ValueError('cálculo aislado '+proc.stderr.decode(errors='replace')[-360:])
        d=w.read(a/'estado.json')
        require(d['shadow_exact'] and not d['orders'] and not d['terminal'] and
                int(dt.datetime.fromisoformat(d['until_utc']).timestamp()*1000)==end and
                w.read(root/'results/prospective_books.json')['through']==end,'cambió corte o perdió equivalencia')
        d['origen_lectura']='informe por intervalos de bloques verificados'
        d['segundos']=round(time.monotonic()-start,3)
        COMPAT.mkdir(exist_ok=True)
        w.put(COMPAT/'detalle.csv',(a/'detalle.csv').read_text(encoding='utf-8-sig'))
        w.put(COMPAT/'estado.json',json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False))
        return d


def select():
    """La fuente nativa siempre gana si está al día. Solo existe un caché de informes."""
    native=w.read(w.COMP/'estado.json')
    at=lambda s:int(dt.datetime.fromisoformat(s['until_utc']).timestamp()*1000)
    source=w.COMP
    until=at(native)
    detail=dict(origen='original',original_ms=until)
    try:
        s=w.read(w.COMP.parent/'results/prospective_books.json')
        end=s['through']
        require(not s['orders'] and not s['terminal'] and not s['stalled'],'fuente no verificable')
        if (COMPAT/'estado.json').is_file():
            previous=w.read(COMPAT/'estado.json')
            if until<at(previous)<=end and previous['from_utc']==native['from_utc']:
                source=COMPAT
                until=at(previous)
        if end>until and (w.COMP/'salud.txt').read_text(encoding='utf-8-sig').strip().endswith('Trazabilidad'):
            # Nunca esperar dentro de una ventana de decisión. El comparador original permanece intacto.
            now=time.time_ns()//1000000
            require(10000<now%w.M5<w.M5-18000 and 0<=now-end<=600000,'fuera de ventana de cálculo')
            with w.ro(w.LIVE/'stream.sqlite') as c:
                multi=c.execute('select 1 from chunks where hi>? and hi<=? and hi-lo>? limit 1',
                    (detail['original_ms'],end,w.M5)).fetchone()
            if multi:
                deadline=time.monotonic()+min(16,(w.M5-now%w.M5)/1000-6)
                d=generate(end,deadline)
                source=COMPAT
                until=at(d)
                detail['calculo_s']=d['segundos']
    except Exception as exc:
        detail['aviso']=type(exc).__name__+' '+str(exc)[-160:]
    if source==COMPAT:detail['origen']='intervalos_verificados'
    detail.update(hasta=until,at=time.time_ns()//1000000)
    w.put(w.OUT/'origen_comparacion.json',json.dumps(detail,ensure_ascii=False,indent=2))
    return source
