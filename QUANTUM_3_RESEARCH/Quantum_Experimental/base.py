import sys,os,time,math,datetime as dt,json,hashlib,shutil
from pathlib import Path
L=Path(__file__).resolve().parent; W=L.parent/'quantum_neural_rust';V=W/'v03';R=L/'results';C=L/'cache';D=86400000
U=L.parent/'Quantum_Unrestricted_Lab'
names=['Core','HybridV1','V1','HybridP3','Logit','P3']
sy=['XAUUSD','US Tech 100','US SP 500','Wall Street 30']
assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
sys.path.insert(0,str(W))
def sha(p):
 with open(p,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def check():
 if (L/'STOP').exists():raise RuntimeError('STOP')
 if shutil.disk_usage(L).free<6*2**30:raise RuntimeError('disk')
def guard(k,a):
 if k in ('socket.connect','socket.bind','os.system','os.startfile','subprocess.Popen') or (k=='import' and a[0].lower().split('.')[0] in ('evolution','metatrader5','win32com','captura','lector')):raise PermissionError(k)
 if k=='sqlite3.connect' and a[0] not in [':memory:',(V/'live/stream.sqlite').as_uri()+'?mode=ro']:raise PermissionError('DB')
 if k=='open' and isinstance(a[0],str) and a[0].lower()!=os.devnull:
  p=Path(os.path.abspath(a[0]))
  if a[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC) and not p.resolve().is_relative_to(L):raise PermissionError('externo')
  if set(x.lower() for x in p.parts)&{'reservas','evolution','prospectivo','k0_transicion_20261215','k0_lab_paralelo','operacion'}:raise PermissionError('protegido')
sys.addaudithook(guard)
check()
def read(p):return json.loads(p.read_bytes())
def save(p,x):
 tmp=p.with_suffix(p.suffix+'.tmp')
 tmp.write_text(json.dumps(x,indent=2,ensure_ascii=False,allow_nan=False,default=lambda a:a.item()),encoding='utf8')
 tmp.replace(p)
assert sha(L/'PROTOCOLO.md')=='59b92a1e5734eddbb731ff9844b83b55a5337f234d25f741c403bbd5b1cf66ed'
terms=read(V/'frozen/spec.json')['terms']
for k,h in read(V/'runtime.json').items():assert sha(V/'frozen'/k)==h
os.environ.update(TEMP=str(C),TMP=str(C),OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
import psutil
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
def room():
 check()
 if psutil.virtual_memory().available<1.6*2**30:raise RuntimeError('memoria')
def now():return time.time_ns()//1000000



