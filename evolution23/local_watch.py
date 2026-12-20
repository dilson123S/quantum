"""Telemetría de solo lectura. No importa módulos de ejecución ni llama al terminal."""
from __future__ import annotations
import datetime as dt
import json
import os
import sqlite3
import time
import xml.etree.ElementTree as ET
from contextlib import closing
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT.parent / "QUANTUM_3_RESEARCH"
LIVE = LAB / "quantum_neural_rust/v03/live"
COMP = LAB / "Quantum_Experimental/competicion"
DEMO = COMP / "enlace/run"
OUT = ROOT / "evolution23/results/reports/local"
CAL = ROOT / "data/experiments/quantum_q72/Q72_BROKER_CALENDAR_EVIDENCE.json"
SY = ('XAUUSD','US Tech 100','US SP 500','Wall Street 30')
ARMS = ('K0_GOLD','K0_NASDAQ','QI_NASDAQ','QI_SP500')
BOG = dt.timezone(dt.timedelta(hours=-5))
M5,DAY = 300000,86400000

def ro(path):
    c=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.25)
    c.execute("pragma query_only=on")
    return closing(c)

def put(path, text):
    tmp=path.with_suffix('.tmp.'+str(os.getpid()))
    try:
        tmp.write_text(text, encoding='utf-8',newline='')
        for attempt in range(6):
            try:
                os.replace(tmp,path)
                return
            except PermissionError:
                if attempt==5:raise
                time.sleep(.03)
    finally:
        tmp.unlink(missing_ok=True)

def read(p):
    # El publicador puede reemplazar un JSON mientras leemos su versión anterior.
    if os.name=='nt':
        import win32file as wf
        with closing(wf.CreateFile(str(p),wf.GENERIC_READ,7,None,wf.OPEN_EXISTING,0,None)) as h:
            raw=wf.ReadFile(h,wf.GetFileSize(h))[1]
    else:
        raw=p.read_bytes()
    return json.loads(raw.decode('utf-8-sig'))

@lru_cache(maxsize=1)
def calendar():
    raw=read(CAL)
    if raw['account_server']!='Deriv-Demo':raise ValueError('Calendario ajeno')
    return raw['symbols']

def closed(symbol,t):
    cfg=calendar().get(symbol,{})
    for z in cfg.get('confirmed_dated_intervals',[]):
        if z.get('source') and z['start_ms']<=t<z['end_ms']:
            return z['status']=='closed'
    w=cfg.get('weekly_structure') or {}
    if w.get('timezone')!='GMT':return False
    a=dt.datetime.fromtimestamp(t/1000,dt.timezone.utc)
    d,m=a.weekday(),a.strftime('%H:%M')
    return (d==5 or d==6 and m<w['sunday_opens'] or d==4 and m>=w['friday_closes']
            or d<4 and w['daily_pause_from']<=m<w['daily_pause_to'])

def classify(e,off=False):
    msg=str(e.get('fault','')).lower()
    if off:return 'mercado_cerrado'
    if any(x in msg for x in ('memoryerror','valueerror memory','disk full','no space left','recursos_confirmados')):
        return 'recursos'
    if any(x in msg for x in ('wrong_terminal:disconnected','connection lost','network is unreachable','disconnected from')):
        return 'desconexion'
    if 'time_sources' in msg or 'valueerror clock' in msg:return 'reloj'
    if any(x in msg for x in ('keyerror','assertionerror','typeerror','indexerror','runtimeerror','traceback','database is locked')):
        return 'fallo_interno'
    if e.get('hold') or e.get('stop'):return 'proteccion'
    if 'stale_quote' in msg or 'old_quote' in msg:return 'cotizacion_antigua'
    if 'revision tardia del proveedor' in msg:return 'revision_cotizaciones'
    if 'k0_feed' in msg or 'k0_context_stale' in msg:return 'fuente_K0'
    if 'valueerror observer' in msg:return 'observador_no_disponible'
    if 'valueerror coverage' in msg:return 'cobertura_incompleta'
    if 'resource_pause' in msg or 'reserva de recursos' in msg:return 'pausa_preventiva'
    return 'sin_evidencia'

def periods(events):
    # Un reinicio aislado, silencio de un proceso o un 6008 no prueban intención.
    result=[]
    opening=None
    for t,k in sorted(events):
        if k in ('apagado_voluntario','reinicio','suspension','cierre_windows'):
            if opening and k=='cierre_windows':continue
            opening=t,k
        elif opening and k in ('arranque','reanudar'):
            start,cause=opening
            if t>start:result.append((start,t,cause))
            opening=None
    return result

def event_code(root):
    provider=root.find('.//{*}Provider').get('Name','').lower()
    n=int(root.find('.//{*}EventID').text)
    data={v.get('Name'):v.text or '' for v in root.findall('.//{*}Data')}
    if n==1074 and provider=='user32':
        action=data.get('param5','').lower()
        if 'restart' in action or 'reinic' in action:return 'reinicio'
        # Algunas actualizaciones usan User32. Exigir evidencia de interacción.
        if ('apag' in action or 'power off' in action or 'shut' in action) and 'explorer.exe' in data.get('param1','').lower():
            return 'apagado_voluntario'
        return 'cierre_windows'
    if provider=='microsoft-windows-kernel-general':
        return {12:'arranque',13:'cierre_windows'}.get(n)
    if provider=='microsoft-windows-kernel-power':
        return {42:'suspension',107:'reanudar',41:'reinicio_inesperado',506:'suspension',507:'reanudar'}.get(n)
    if provider=='microsoft-windows-power-troubleshooter' and n==1:return 'reanudar'
    if n==2004 and 'resource-exhaustion' in provider:return 'recursos'
    if 'wlan-autoconfig' in provider:return {8001:'wifi_conectado',8003:'wifi_desconectado'}.get(n)

def system_events(since,now):
    import win32evtlog as we
    for channel,ids in [('System',[1074,12,13,42,107,41,506,507,1,2004]),
                        ('Microsoft-Windows-WLAN-AutoConfig/Operational',[8001,8003])]:
        filt=' or '.join('EventID='+str(n) for n in ids)
        xpath=f"*[System[({filt}) and TimeCreated[timediff(@SystemTime)<={max(1,now-since)}]]]"
        try:
            h=we.EvtQuery(channel,we.EvtQueryChannelPath|we.EvtQueryReverseDirection,xpath)
            while True:
                part=we.EvtNext(h,64)
                if not part:break
                for ev in part:
                    node=ET.fromstring(we.EvtRender(ev,we.EvtRenderEventXml))
                    k=event_code(node)
                    if k:
                        t=dt.datetime.fromisoformat(node.find('.//{*}TimeCreated').get('SystemTime'))
                        yield int(t.timestamp()*1000),k,'Windows'
        except (OSError,we.error) as exc:
            yield now,'registro_inaccesible',channel+' '+str(exc.args[0])

def journal(since,now):
    # Solo transiciones de conectividad del diario local aislado.
    day=dt.datetime.fromtimestamp(since/1000,BOG).date()
    while day<=dt.datetime.fromtimestamp(now/1000,BOG).date():
        path=COMP/'MT5_Flexible/logs'/f'{day:%Y%m%d}.log'
        if path.is_file():
            with path.open(encoding='utf-16',errors='replace') as f:
                for line in f:
                    if "'-102'" not in line:continue
                    kind=('desconexion' if 'connection to Deriv-Demo lost' in line else
                          'reconexion' if 'terminal synchronized with' in line else None)
                    if not kind:continue
                    try:t=dt.datetime.fromisoformat(f"{day}T"+line.split('\t')[2]).replace(tzinfo=BOG)
                    except (IndexError,ValueError):continue
                    ms=int(t.timestamp()*1000)
                    if since<=ms<=now:yield ms,kind,'MT5 D002'
        day+=dt.timedelta(days=1)

def reader_events(since,now):
    # Un aviso de escritura es un incidente técnico. No cuantifica tiempo de caída.
    source=LAB/'k0_transicion_20261215/memoria/captura.log'
    if not source.is_file():return
    with source.open(encoding='utf-8',errors='replace') as file:
        for line in file:
            if line[4:5]!='-' or line[23:25]!='Z ':continue
            try:t=int(dt.datetime.fromisoformat(line[:24]).timestamp()*1000)
            except ValueError:continue
            if not since<=t<=now:continue
            msg=line[25:].lower()
            if 'winerror 5' in msg and 'estado.tmp' in msg:kind='error_publicacion_local'
            elif 'ipc no disponible' in msg:kind='canal_local_no_disponible'
            elif msg.startswith('identidad'):kind='verificacion_identidad'
            elif msg.startswith('inicio '):kind='inicio_lector'
            elif any(x in msg for x in ['assertionerror','keyerror','runtimeerror','typeerror']):kind='fallo_interno'
            else:continue
            yield t,kind,'lector K0'

def market_events(since,now):
    # No se consulta la cinta, ni se usa el precio como dato de aprendizaje.
    with ro(LAB/'k0_transicion_20261215/memoria/recepcion.sqlite') as c:
        for t,s,reason in c.execute("select ms,s,causa from incidencias where ms between ? and ?",(since,now)):
            if reason.startswith('Sufijo verificado x3 ') and 'solo_contexto' in reason:
                n=reason.split()[3]
                yield t,'recuperacion_solo_contexto',s+(' · '+n+' ticks' if n.isdigit() else '')
            elif 'revision tardia del proveedor' in reason:
                yield t,'discrepancia_cotizaciones',s
            elif 'brecha' in reason:
                yield t,'brecha_cotizaciones',s

def snapshot(now):
    import psutil, shutil
    out={'ram_mb':psutil.virtual_memory().available//2**20,'free_mb':shutil.disk_usage(OUT).free//2**20,
         'boot':int(psutil.boot_time()),'at':now,'errors':[]}
    def get(path):
        try:return read(path)
        except (OSError,ValueError) as e:
            out['errors'].append([path.name,type(e).__name__])
            return {}
    a=get(ROOT/'evolution/results/observer.json')
    s=get(DEMO/'estado.json')
    v=get(LIVE/'status.json')
    k0=get(LAB/'k0_transicion_20261215/memoria/estado.json')
    out['cursors']={k:x.get('consultado') for k,x in k0.get('flujos',{}).items()}
    out['feed_issues']={k:classify({'fault':msg}) for k,msg in k0.get('errores',{}).items()}
    pre=s.get('preflight') or {}
    src=v.get('source') or {}
    try:at=int(dt.datetime.fromisoformat(a.get('at_utc','')).timestamp()*1000)
    except ValueError:at=0
    # Comparar contra el instante de lectura, después de tomar los snapshots.
    check_at=time.time_ns()//1000000
    def fresh(stamp,age):return 0<=check_at-(stamp or 0)<age
    out['principal']=bool(a.get('connection')=='Deriv-Demo' and fresh(at,60000) and a.get('four_demo_armed') and a.get('entries_enabled'))
    out['main_ready']=a.get('ready_sources') or []
    out['flex']=bool(s.get('mode')=='demo' and s.get('account')=='D002' and s.get('profile')=='HybridV1_Flexible' and
                     s.get('permits') and not s.get('hold') and not s.get('stop') and fresh(s.get('ts'),16000)
                     and fresh(s.get('clock'),90000) and fresh(s.get('last_valid'),90000) and pre.get('server')=='Deriv-Demo'
                     and pre.get('suffix')=='D002' and pre.get('hedge'))
    out['flex_ready']=[k for k,b in pre.get('ready',{}).items() if b]
    out['flex_state']='habilitada' if out['flex'] else (
        'sin_telemetria' if not fresh(s.get('ts'),16000) else
        classify(dict(s,fault=(s.get('errors') or {}).get('guard','')),all(closed(x,now) for x in SY)))
    if not out['flex'] and (s.get('hold') or s.get('stop')):out['flex_state']='proteccion'
    out['neural']=bool(fresh(v.get('ms'),30000) and fresh(v.get('through'),390000) and (v.get('context') or {}).get('ready')
                       and not v.get('error') and not v.get('stalled') and src.get('state')=='watching' and fresh(src.get('ms'),60000))
    out.update(through=v.get('through'),last_batch=s.get('last_batch'),hold=s.get('hold'),stop=s.get('stop'),src=src.get('state'))
    # Samples of published state, never execution receipts. Do not log raw terminal messages.
    out.update(flex_ts=s.get('ts'),flex_valid=s.get('last_valid'),flex_clock=s.get('clock'),
               feed_ms=src.get('ms'),feed_until=src.get('until'),feed_lag=src.get('lag'))
    fault=v.get('error') or src.get('state') or ''
    if src.get('state')=='resource_pause' and fresh(src.get('ms'),60000):
        out['pausa_fuente']=True
        if out['ram_mb']<=1433 or out['free_mb']<=6144:
            fault='recursos_confirmados'
        elif not v.get('error'):
            fault='resource_pause'
    out['cause']=classify(dict(out,fault=fault)) if not out['neural'] else 'observador_activo'
    return out

def collect(db,now,first):
    db.executescript("""create table if not exists samples(minute integer primary key, data text);
        create table if not exists events(ms integer,kind text,source text,primary key(ms,kind,source));
        create table if not exists marks(k text primary key,t integer);""")
    sample=snapshot(now)
    previous=db.execute("select minute,data from samples order by minute desc limit 1").fetchone()
    last=json.loads(previous[1]) if previous else {}
    changes=[]
    for k in ('flex_state','cause'):
        if sample[k]!=last.get(k):
            changes.append((now,sample[k],'D002 muestreo' if k=='flex_state' else 'NanoJev muestreo'))
    for name in set(sample.get('feed_issues',{})) | set(last.get('feed_issues',{})):
        state=sample.get('feed_issues',{}).get(name)
        if state!=last.get('feed_issues',{}).get(name):
            changes.append((now,state or 'fin_alerta','K0 '+name))
    if not previous or previous[0]!=now//60000:
        db.executemany("insert or ignore into events values(?,?,?)",changes)
        db.execute('insert or ignore into samples values(?,?)',(now//60000,json.dumps(sample,separators=(',',':'))))
    prev=db.execute("select t from marks where k='windows'").fetchone()
    since=max(first,prev[0]-600000 if prev else first)
    for row in system_events(since,now):
        db.execute("insert or ignore into events values(?,?,?)",row)
    if not prev or now-prev[0]>120000 or (now//60000)%5==4:
        try:
            db.executemany('insert or ignore into events values(?,?,?)',journal(max(first,since-DAY),now))
        except OSError:
            db.execute('insert or ignore into events values(?,?,?)',(now,'registro_inaccesible','MT5 D002'))
    prior=db.execute("select t from marks where k='captura'").fetchone()
    if not prior or now-prior[0]>=290000:
        try:
            db.executemany('insert or ignore into events values(?,?,?)',reader_events(max(first,prior[0]-60000) if prior else first,now))
            db.execute("insert or replace into marks values('captura',?)",(now,))
        except OSError:
            db.execute('insert or ignore into events values(?,?,?)',(now,'registro_inaccesible','lector K0'))
    last_k=db.execute("select t from marks where k='k0'").fetchone()
    try:
        db.executemany("insert or ignore into events values(?,?,?)",market_events(
            max(first,last_k[0]-60000) if last_k else first,now))
        db.execute("insert or replace into marks values('k0',?)",(now,))
    except (sqlite3.Error,OSError):
        db.execute('insert or ignore into events values(?,?,?)',(now,'registro_inaccesible','incidencias K0'))
    db.execute("insert or replace into marks values('windows',?)",(now,))
    db.commit()
    return sample
