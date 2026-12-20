from manifest import *
import os,psutil,shutil,sqlite3,datetime as dt,csv,math,subprocess
assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
os.chdir(P)
for n in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','POLARS_MAX_THREADS','RAYON_NUM_THREADS','NUMEXPR_NUM_THREADS']:os.environ[n]='1'
os.environ['CUDA_VISIBLE_DEVICES']=''
W=P/'scratch';O=P/'results';D=86400000;R=J/'results';H=L/'neural_continuidad_20261217';Z=L/'quantum_rust_runtime'
E=X/'competicion/enlace';F=P/'configs'
SY=['XAUUSD','US Tech 100','US SP 500','Wall Street 30']
def load(p):return json.loads(p.read_bytes())
def dump(f,obj):
 p=Path(f);tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=1,allow_nan=False,default=str),encoding='utf8');tmp.replace(p)
def once(p,b):
 if p.exists():assert p.read_bytes()==b,p
 else:
  with p.open('xb') as f:f.write(b)
def pin():
 once(F/'seal.json',json.dumps({p.name:hashfile(p) for p in sorted(F.glob('*.json')) if p.name!='seal.json'},sort_keys=True).encode())
def now():return time.time_ns()//1000000
proc=psutil.Process();proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
def room():
 for _ in range(100):
  if (P/'STOP').exists() or (X/'STOP').exists():raise ValueError('STOP')
  t=now();m=psutil.virtual_memory().available/2**20;f=shutil.disk_usage(P).free/2**30
  if t%300000<7500 or t%300000>285000:time.sleep(2);continue
  try:
   s=load(E/'run/estado.json');v=load(V/'live/status.json');a=load(Q/'evolution23/results/reports/local/salud.json')
   if m>2600 and f>7.5 and abs(t-s['ts'])<20000 and abs(t-v['ms'])<30000 and t-a['at']<125000 and not v['error'] and not v['stalled'] and s['mode']=='demo' and s['account']=='D002' and a['principal'] and s['hold'] in (None,'fill_or_protection'):return
  except OSError:pass
  time.sleep(2)
 raise ValueError('continuity')
def stat(tag,extra=0):
 p=O/'resource_usage.csv'
 with p.open('a',newline='') as f:
  w=csv.writer(f)
  if f.tell()==0:w.writerow(['utc_ms','stage','free_mib','free_gib','parent_peak_mib','cpu_sec','child_peak_mib'])
  w.writerow([now(),tag,psutil.virtual_memory().available//2**20,round(shutil.disk_usage(P).free/2**30,2),proc.memory_info().peak_wset//2**20,sum(proc.cpu_times()[:2]),extra])
def audit(event,args):
 if event in ('socket.connect','socket.bind','os.system','os.startfile') or (event=='import' and args[0].lower().split('.')[0] in ('metatrader5','win32com','evolution')):raise PermissionError(event)
 if event=='open' and isinstance(args[0],str) and args[0].lower()!=os.devnull and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
  if not Path(args[0]).resolve().is_relative_to(P):raise PermissionError(args[0])
 if event=='sqlite3.connect' and args[0] not in [x.as_uri()+'?mode=ro' for x in (E/'run/demo.sqlite',V/'live/stream.sqlite')]:raise PermissionError(event)
sys.addaudithook(audit);pin()
import numpy as np,polars as pl
def csvread(p):
 with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def read(p):return pl.read_csv(p,infer_schema_length=10000,null_values=['NaN','nan'])
