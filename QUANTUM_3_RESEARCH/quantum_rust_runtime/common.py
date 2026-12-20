"""Frontera de lectura. Todas las escrituras de evidencia quedan dentro de este proyecto."""
from pathlib import Path
import os,sys,json,hashlib,sqlite3,time,datetime as dt,csv,math,shutil,psutil
from contextlib import closing
if not (__debug__ and sys.flags.isolated and sys.dont_write_bytecode):raise RuntimeError("use -I -B")
P=Path(__file__).resolve().parent
L=P.parent
J=L/'quantum_neural_rust'
V=J/'v03'
D=V/'live'
C=L/'Quantum_Experimental/competicion'
Q=L.parent/'quantum'
RESULT=Q/'evolution23/results'
OLD=RESULT/'auditoria_local_20261217'
FIX=RESULT/'correccion_D002_20261217'
OUT=P/'evidence'
OUT.mkdir(exist_ok=True)
def load(p):return json.loads(p.read_bytes())
def encode(x):return json.dumps(x,allow_nan=False,separators=(',',':'),sort_keys=True,ensure_ascii=False)
def sha(x):return hashlib.sha256(x).hexdigest()
def hx(x):return sha(encode(x).encode())
def filehash(f):return sha(f.read_bytes())
def now():return time.time_ns()//1000000
def local(t):return dt.datetime.fromtimestamp(t/1000,dt.timezone(dt.timedelta(hours=-5))).isoformat(timespec='milliseconds')
def need(x,why):
 if not x:raise ValueError(why)
def ro():
 db=sqlite3.connect((D/'stream.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.025,isolation_level=None)
 db.execute('pragma query_only=on')
 return closing(db)
def output(name,rows,fields=()):
 p=P/name;tmp=p.with_suffix('.part')
 with tmp.open('w',encoding='utf8',newline='') as f:
  w=csv.DictWriter(f,fieldnames=fields or list(rows[0]));w.writeheader();w.writerows(rows)
 tmp.replace(p)
def dump(name,x):
 f=P/name;tmp=f.with_suffix('.part')
 tmp.write_text(json.dumps(x,indent=2,allow_nan=False,ensure_ascii=False),encoding='utf8')
 tmp.replace(f)
def once(p,b):
 if p.exists():need(p.read_bytes()==b,'conflicting immutable record '+str(p));return
 tmp=p.with_name(p.name+f'.{os.getpid()}.tmp')
 with tmp.open('xb') as f:f.write(b);f.flush();os.fsync(f.fileno())
 try:os.link(tmp,p)
 except FileExistsError:need(p.read_bytes()==b,'immutable conflict')
 finally:tmp.unlink()
def immutable(p,x):once(p,encode(x).encode())
def resources():
 need(psutil.virtual_memory().available>=2048*2**20 and shutil.disk_usage(P).free>=7*2**30,'resources')
 need(not any((p/'STOP').exists() for p in [P,D,C,C.parent,C/'enlace']),'stop')
def pause():
 resources()
 phase=now()%300000
 if phase>=285000 or phase<7000:time.sleep(((300000-phase if phase>=285000 else -phase)+7100)/1000)
 resources()
os.environ.update(OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
MODEL='be480eeaeac6c30212015605823f56ae3343a83d243ecbaaf7e0a7f08358c26e'
SPEC=load(V/'frozen/spec.json')
SY=SPEC['syms']
STEP=300000
TF=(5,15,60)
END=load(P/'protocol.json')['historical_end']
SEED=V/'consolidation/initial_H1.json'
INITIAL=load(SEED)['bars']
SH=filehash(SEED)
def pins():
 need(filehash(V/'frozen/weights1.npz')==MODEL and filehash(V/'frozen/spec.json')=='5451edfa0cd7217a4a3dd222f112a39f197f51b6473bcd0111ea9f5920beab30','frozen weights')
 for f,h in load(V/'latencia/manifest.json').items():need(filehash(V/f)==h.lower(),'pin '+f)
 need(SH==load(V/'consolidation/evidence/context_audit.json')['context_sha'],'seed')
def tables(db,u):
 # called outside the live hot path
 frames={(j,k):list(INITIAL[j]) if k==60 else [] for j in range(4) for k in TF}
 for j,k,b in db.execute('select j,k,raw from bars where t<=? order by j,k,t',(u,)).fetchall():
  frames[j,k].append(json.loads(b))
 return frames
SQL="""select f.j,f.t,f.atr,f.sealed,f.available,f.model_hash,f.source_hash,f.payload,x.commit_ms,c.side,c.stamp,c.action,c.spec,c.ref
from forecasts f join timing x on f.t=x.t join choices c on c.request=f.t and c.j=f.j where c.book='Hybrid' and c.ref like 'N|%' """
def check_row(r,when,t,src):
 j,u,atr,seal,available,m,h,p,lag,side,stamp,action,spec,ref=r
 need(u==t and j in range(4) and math.isfinite(atr) and atr>0,'geometry')
 need(t<=available<=seal==stamp<=t+lag<=when<t+1000,'late')
 need(m==MODEL and h==src,'model_or_source')
 need(json.loads(spec)==dict(expert='V1',atr=atr,forecast=t*10+j) and ref==f'N|{t*10+j}|{side}','id')
 x=json.loads(p)[0];b=x['V1_buy'];s=x['V1_sell']
 need(math.isfinite(b) and math.isfinite(s) and side==x['V1_side']==(0 if max(b,s)<.1 else 1 if b>=s else -1) and action==('propose' if side else 'abstain'),'side')
 return dict(symbol=SY[j],j=j,t=t,ref=ref,model=m,side=side,buy=b,sell=s,atr=atr,available=available,seal=seal,commit=t+lag,quote_hash=h,forecast_hash=sha(p.encode()),received=when,expires=t+5000,receive_before=t+1000)
def proof(frames,j,t):
 own=[];cross=[]
 for k in TF:
  v=frames[j,k]
  need(len(v)>=74 and 0<=t-v[-1][1]<60000*k and v[-1][9]==1,'local_context')
  own.append(hx(v))
 for i in range(4):
  pair=frames[i,5][-2:]
  ok=len(pair)==2 and pair[0][1]==t-STEP and pair[1][1]==t
  if ok:
   need(all(r[9] and r[5]>0 for r in pair),'corrupt_peer')
   cross.append([r[5] for r in pair])
  else:
   # Only an absence already encoded by the frozen producer, never a replacement value.
   cross.append('missing_mask')
 return hx([j,t,own,cross,filehash(V/'frozen/spec.json')]),cross
