from pathlib import Path
import datetime as dt, sys,json,hashlib,shutil,os
ROOT=Path(__file__).resolve().parent
Q5=ROOT.parent.parent/'quantum/data/experiments/quantum_q5'
INV=ROOT.parent/'portabilidad_inventario_20261215'
OUT=ROOT/'results'
CACHE=ROOT/'cache'
M=60000
DAY=M*1440
def read(f):return json.loads(Path(f).read_bytes())
def hashfile(f):return hashlib.sha256(Path(f).read_bytes()).hexdigest()
def write(f,x):
 f=Path(f)
 f.write_text(json.dumps(x,ensure_ascii=False,allow_nan=False,indent=2,default=str)+'\n','utf8')
def utc():return dt.datetime.now(dt.timezone.utc).isoformat()
def room():
 if shutil.disk_usage(ROOT).free<6*1024**3:raise RuntimeError('Se protege la reserva del lector')
def day(t):return (dt.date.fromisoformat(t)-dt.date(1970,1,1)).days
def date(d):return dt.date(1970,1,1)+dt.timedelta(days=int(d))
def iso(x):return dt.datetime.fromtimestamp(int(x)/1000,dt.timezone.utc).isoformat(timespec='milliseconds')
def require(ok,why):
 if not ok:raise ValueError(why)
def guard():
 if 'MetaTrader5' in sys.modules:raise RuntimeError('entorno')
 def block(k,a):
  if k=='import' and a[0].split('.')[0].lower() in ('metatrader5','evolution','lector','captura','requests','win32com'):raise PermissionError('aislamiento')
  if k.startswith(('sqlite3.connect','socket.connect','socket.bind','socket.getaddrinfo','os.system','os.startfile','os.exec','os.spawn','subprocess.Popen')):raise PermissionError('sin transporte')
  if k=='open' and isinstance(a[0],str):
   p=os.path.normcase(os.path.abspath(a[0]))
   if any(w in p for w in ('k0_transicion','k0_lab_paralelo','\\evolution\\','\\reservas\\','\\prospectivo\\')):raise PermissionError('reservado')
   if a[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC) and not p.startswith(os.path.normcase(str(ROOT))+os.sep) and a[0]!=os.devnull:raise PermissionError('destino externo')
 sys.addaudithook(block)
def isolation():
 denied=[]
 for name in ('MetaTrader5','evolution','captura'):
  try:__import__(name)
  except PermissionError:denied.append(name)
 for k in ['socket.connect','subprocess.Popen','sqlite3.connect','os.startfile']:
  try:sys.audit(k,'dry')
  except PermissionError:denied.append(k)
 require(len(denied)==7,'aislamiento')
 return denied
CONF=ROOT/'config'
S=read(CONF/'strategies.yaml')
I=read(CONF/'instruments.yaml')
E=read(CONF/'experiment_manifest.json')
ARMS=E['arms']
START=day(E['warmup'])
END=day(E['periods']['S'][1])
def locked():
 files={p.name:hashfile(p) for p in CONF.iterdir() if p.is_file()}
 fn=ROOT/'preregistro.json'
 if not fn.exists():write(fn,dict(utc=utc(),hashes=files,prohibido='Ajustes tras conocer pagos'))
 require(read(fn)['hashes']==files,'cambio en especificación')
