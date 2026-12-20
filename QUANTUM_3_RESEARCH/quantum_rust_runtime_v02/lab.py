from pathlib import Path
import sys,os,json,hashlib,time,sqlite3,psutil,csv,shutil,subprocess
P=Path(__file__).resolve().parent;L=P.parent;Q=L.parent/'quantum';J=L/'quantum_neural_rust';V=J/'v03';X=L/'Quantum_Experimental';C=X/'competicion';E=C/'enlace';Z=L/'quantum_rust_runtime';G=L/'nanojev_geometry_intelligence';H=L/'neural_continuidad_20261217'
B=P/'backup';W=P/'work';W.mkdir(exist_ok=True)
assert sys.flags.isolated and sys.dont_write_bytecode and __debug__
for k in ['OPENBLAS_NUM_THREADS','POLARS_MAX_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS']:os.environ[k]='1'
os.chdir(P)
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
def load(p):return json.loads(Path(p).read_bytes())
def sha(p):
 with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def dump(p,d):Path(p).write_text(json.dumps(d,indent=1,ensure_ascii=False,allow_nan=False,default=str),encoding='utf8')
def write(p,items):
 with Path(p).open('w',encoding='utf8',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in items for k in r)));w.writeheader();w.writerows(items)
def rows(p):
 with Path(p).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def now():return time.time_ns()//1000000
def room():
 for _ in range(120):
  if (P/'STOP').exists():raise RuntimeError('lab stop')
  t=now()
  if 8500<t%300000<281000 and psutil.virtual_memory().available>2600*2**20 and shutil.disk_usage(P).free>8*2**30:
   s=load(E/'run/estado.json');a=load(Q/'evolution23/results/reports/local/salud.json')
   if s['hold']=='fill_or_protection' and s['account']=='D002' and a['principal'] and abs(s['ts']-t)<20000:return
  time.sleep(1)
 raise ValueError('continuity')
def log(tag,extra=0,cpu=0):
 p=P/'resource_usage.csv';u=psutil.Process()
 with p.open('a',newline='') as f:
  w=csv.writer(f)
  if not f.tell():w.writerow(['utc_ms','stage','available_mib','free_gib','peak_mib','cpu_seconds','child_peak_mib','child_cpu'])
  w.writerow([now(),tag,psutil.virtual_memory().available//2**20,round(shutil.disk_usage(P).free/2**30,2),u.memory_info().peak_wset//2**20,sum(u.cpu_times()[:2]),extra,cpu])
def ro(name):
 db=sqlite3.connect((B/name).as_uri()+'?mode=ro&immutable=1',uri=True);db.row_factory=sqlite3.Row;return db
def runbin(exe,*args):
 room();p=subprocess.Popen([str(exe),*args],creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS|subprocess.CREATE_NO_WINDOW)
 u=psutil.Process(p.pid);peak=cpu=0
 try:
  while p.poll() is None:
   try:
    peak=max(peak,u.memory_info().peak_wset//2**20);cpu=sum(u.cpu_times()[:2])
    if not 8500<now()%300000<281000 or psutil.virtual_memory().available<2600*2**20 or (P/'STOP').exists():u.suspend();room();u.resume()
   except psutil.NoSuchProcess:break
   time.sleep(.1)
 finally:
  if p.poll() is None:p.terminate()
  p.wait()
 assert p.returncode==0
 log(exe.name,peak,cpu)
SY=['XAUUSD','US Tech 100','US SP 500','Wall Street 30']
def restrict(event,args):
 if event in ('socket.connect','socket.bind','os.system','os.startfile'):raise PermissionError(event)
 if event=='open' and isinstance(args[0],str) and args[0].lower()!=os.devnull and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_TRUNC):
  if not Path(args[0]).resolve().is_relative_to(P):raise PermissionError(args[0])
sys.addaudithook(restrict)
