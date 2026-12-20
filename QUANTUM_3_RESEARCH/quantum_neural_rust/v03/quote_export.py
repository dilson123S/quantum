"""One-way quote source. Runs separately in the terminal owner's Python. No path or command input."""
import sys,time,os,json,datetime as dt,shutil,msvcrt,hashlib
from pathlib import Path
os.environ.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
import psutil,numpy as np
HERE=Path(__file__).resolve().parent
D=HERE/'live';Q=D/'quotes'
BASE=HERE.parents[2]/'quantum'/'evolution'/'results'
TERM=Path(r'C:\Program Files\MetaTrader 5\terminal64.exe')
MS=300000
begin=1797379200000 # 2026-12-16 00:00 UTC
assert dt.datetime.fromtimestamp(begin/1000,dt.timezone.utc).isoformat()=='2026-12-16T00:00:00+00:00'
pin=-101
def now():return time.time_ns()//1000000
def publish(p,o):
 f=p.with_suffix('.stage')
 f.write_text(json.dumps(o,sort_keys=True),encoding='utf8')
 os.replace(f,p)
def restrict(k,a):
 if k in ('socket.connect','subprocess.Popen','os.system','os.startfile','sqlite3.connect'):raise PermissionError(k)
 if k=='open' and isinstance(a[0],str) and a[0].lower()!=os.devnull and a[2]&(os.O_WRONLY|os.O_CREAT|os.O_RDWR|os.O_TRUNC):
  if not Path(a[0]).resolve().is_relative_to(D):raise PermissionError('only exchange')
def terminal():
 ids=[p.pid for p in psutil.process_iter(['name','exe']) if p.info['name']=='terminal64.exe' and p.info['exe'] and Path(p.info['exe'])==TERM]
 if len(ids)!=1:raise ValueError('terminal not unique')
 return ids[0]
def connect():
 pid=terminal()
 from MetaTrader5 import initialize,terminal_info,account_info,symbol_info,copy_ticks_range,shutdown,COPY_TICKS_ALL,ACCOUNT_TRADE_MODE_DEMO
 for key,mod in list(sys.modules.items()):
  if key.split('.')[0]=='MetaTrader5':
   for name in tuple(vars(mod)):
    if name.startswith('order_') or name in ('login','symbol_select','market_book_add','market_book_release'):delattr(mod,name)
 assert all(not any(n.startswith('order_') for n in vars(mod)) for k,mod in sys.modules.items() if k.split('.')[0]=='MetaTrader5')
 if not initialize(path=str(TERM),timeout=3500):raise ValueError('no IPC')
 def identity():
  ti=terminal_info();a=account_info()
  if not (psutil.pid_exists(pid) and ti and ti.connected and Path(ti.path)==TERM.parent and a and a.login==pin and a.server=='Deriv-Demo' and a.currency=='USD' and a.trade_mode==ACCOUNT_TRADE_MODE_DEMO):raise ValueError('identity')
 identity()
 def read(s,l,h):
  if not (begin<=l<h<=now() and h-l<=3600000 and s in spec['syms']):raise ValueError('interval')
  x=symbol_info(s);c=spec['terms'][s]
  if not x or x.digits!=2 or x.trade_tick_size!=.01 or x.trade_contract_size!=c['contract'] or x.currency_profit!='USD':raise ValueError('unit '+s)
  stamp=lambda v:dt.datetime.fromtimestamp(v/1000,dt.timezone.utc)
  z=copy_ticks_range(s,stamp(l),stamp(h),COPY_TICKS_ALL)
  if z is None:raise ValueError('missing '+s)
  z=z[(z['time_msc']>=l)&(z['time_msc']<h)]
  v=np.stack([z['time_msc']-l,z['bid']*100,z['ask']*100],axis=1)
  if not (np.isfinite(v).all() and (abs(v-v.round())<1e-5).all() and (np.diff(v[:,0])>=0).all() and (v[:,1]>0).all() and (v[:,1]<=v[:,2]).all() and (v<2**31).all()):raise ValueError('quote '+s)
  return np.rint(v).astype('<i4')
 return read,identity,shutdown
def status(**kw):
 publish(D/'feed.json',dict(pid=os.getpid(),ms=now(),source='Deriv-Demo',capability='read quotes only',**kw))
def room():
 return (shutil.disk_usage(D).free>6*2**30 and psutil.virtual_memory().available>1.4*2**30 and psutil.Process().memory_info().rss<225*2**20 and all(time.time()-(BASE/f).stat().st_mtime<m for f,m in [('observer.json',60),('supervision.json',45)]))
def run():
 global spec
 spec=json.loads((HERE/'frozen/spec.json').read_bytes())
 Q.mkdir(exist_ok=True)
 assert D.resolve()==D and Q.resolve()==Q
 psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
 sys.addaudithook(restrict)
 lock=(D/'feed.lock').open('a+b');lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
 state=D/'feed_cursor.json'
 pos=json.loads(state.read_bytes())['until'] if state.exists() else begin
 assert begin<=pos<=now() and pos%MS==0
 last=0;fn=None
 while not (D/'STOP').exists():
  try:
   if not room():
    status(state='resource_pause',until=pos);time.sleep(6);continue
   h=now()//MS*MS
   if h<=pos:
    if now()-last>12000:status(state='watching',until=pos);last=now()
    time.sleep(max(.075,min(3,(pos+MS-now()-80)/1000)));continue
   if not fn:fn=connect()
   read,identity,shutdown=fn
   if sum(u.stat().st_size for u in Q.glob('*.npz'))>=384*2**20:raise ValueError('storage budget')
   hi=pos+min(MS*12,h-pos)
   p=Q/f'{pos}.npz'
   if not p.exists():
    identity()
    src=[read(s,pos,hi) for s in spec['syms']]
    identity()
    stamp=now()
    tmp=Q/f'{pos}.part'
    with tmp.open('wb') as f:np.savez_compressed(f,*src,interval=np.array([pos,hi,stamp],dtype='i8'))
    os.replace(tmp,p)
   with np.load(p,allow_pickle=False) as a:
    low,hi,stamp=map(int,a['interval'])
    assert pos==low and low<hi<=stamp<=now() and hi%MS==0
    sizes=[len(a['arr_'+str(i)]) for i in range(4)]
   publish(state,dict(until=hi,sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
   pos=hi
   status(state='synced' if hi==h else 'context',until=pos,counts=sizes,lag=stamp-hi)
   last=now();time.sleep(.6)
  except Exception as e:
   status(state='retry',until=pos,reason=type(e).__name__+' '+str(e)[:110])
   if fn:fn[2]();fn=None
   time.sleep(15)
 if fn:fn[2]()
if __name__=='__main__':run()

