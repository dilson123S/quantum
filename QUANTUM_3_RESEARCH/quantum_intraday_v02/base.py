"""Aislamiento y funciones originales verificadas, sin editar el proyecto V0."""
from pathlib import Path
import hashlib,sys,json,os,datetime as dt
L=Path(__file__).resolve().parent
R=L/'results';C=L/'cache'
OLD=L.parent/'quantum_intraday_lab'
CFG=json.loads((L/'config/protocolo.json').read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(v,msg):
 if not v:raise ValueError(msg)
def now():return dt.datetime.now(dt.timezone.utc).isoformat()
def dump(f,d):f.write_text(json.dumps(d,ensure_ascii=False,indent=2,default=str,allow_nan=False)+'\n','utf8')
def freeze():
 check(sha(OLD/'manifest.json')==CFG['parent'] and sha(L/'config/especificacion.txt')==CFG['spec'],'origen')
 files={p.name:sha(p) for p in (L/'config').iterdir()}
 path=L/'preregistro.json'
 if not path.exists():dump(path,dict(at=now(),files=files,parent=CFG['parent']))
 check(json.loads(path.read_bytes())['files']==files,'protocolo modificado')
 return sha(path)
def guard():
 check(__debug__ and sys.dont_write_bytecode and sys.flags.isolated,'usar -I -B')
 def denied(k,a):
  if k=='import' and a[0].split('.')[0].lower() in ('metatrader5','evolution','captura','lector','win32com'):raise PermissionError(k)
  if k=='sqlite3.connect' and a[0]==':memory:':return
  if k.startswith(('socket.connect','socket.bind','subprocess.Popen','os.system','os.startfile','os.exec','os.spawn')):raise PermissionError(k)
  if k=='sqlite3.connect':raise PermissionError(k)
  if k=='open' and isinstance(a[0],str):
   p=os.path.normcase(os.path.abspath(a[0]))
   if any(w in p for w in ('k0_transicion','k0_lab_paralelo','\\evolution\\','\\reservas\\','\\prospectivo\\')):raise PermissionError('reserva')
   if a[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC) and not p.startswith(os.path.normcase(str(L))+os.sep) and a[0]!=os.devnull:raise PermissionError('fuera del laboratorio')
 sys.addaudithook(denied)
def verify_old(full=False):
 check(sha(OLD/'manifest.json')==CFG['parent'],'huella')
 for rel,h in json.loads((OLD/'manifest.json').read_bytes())['sha256'].items():
  if full or rel.endswith(('.py','.yaml','.json')):check(sha(OLD/rel)==h,rel)
sys.path.insert(0,str(OLD))
import numpy as np,pandas as pd
from common import I,S,M,DAY,date,day,iso,room
from data.tick_reader import tape
from data.session_calendar import trading,schedule,session,period
from features.regime import panel,load_frames,values
from strategies.base_strategy import stream,ready,serial,eventid
from simulation.position_engine import run_rows
from simulation.execution_engine import admit
from validation.bootstrap import estimate,weights,bundle,blocks,week
from validation.statistical_tests import holm
from validation.walk_forward import draw
TARGET=CFG['instruments']
def old(f,cols=None):return pd.read_csv(OLD/'results'/(f+'.csv'),float_precision='round_trip',low_memory=False,usecols=cols)
def src(f):
 x=old(f);return x[(x.strategy=='IMPULSE')&(x.arm=='base')].copy()
def save(x,n):
 df=x if isinstance(x,pd.DataFrame) else pd.DataFrame(x)
 df.to_csv(R/(n+'.csv'),index=False)
def frame(n):return pd.read_csv(R/(n+'.csv'),float_precision='round_trip',low_memory=False)
def signed():
 h=freeze();p=json.loads((R/'parity.json').read_bytes())
 check(p['ok'] and p['freeze']==h and p['A_B']==1487,'paridad')
