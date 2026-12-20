import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
"""Adaptación V03 del contrato observe.py. Propuestas selladas en menos de un segundo. Sin terminal."""
import stream_features as fast
from consolidation import books,review
seed=None
cohort=None
active={}
def setup(db):
 global cohort,seed,frame_cache
 if seed is None and (books.P/'initial_H1.json').is_file() and (books.P/'evidence/context_audit.json').is_file():
  pack=books.context(books.P/'initial_H1.json')
  cohort=books.start(db,pack[0])
  seed=pack;frame_cache=None
 elif seed is None and db.execute("select 1 from rollout").fetchone():raise ValueError('missing seed')
def paired_state(db,t):
 key=t//DAY
 if key not in active:
  active.clear();active[key]=[books.active_days(db,j,key,cohort) for j in range(4)]
 return active[key]
import msvcrt,sqlite3,traceback,contextlib
from research.parity import BARS
def now():return time.time_ns()//1000000
def open_db():
 db=sqlite3.connect(str(D/'stream.sqlite'),timeout=2)
 db.execute('pragma synchronous=FULL')
 db.executescript("""
 CREATE TABLE IF NOT EXISTS state(start integer,pos integer,source_chain text);
 CREATE TABLE IF NOT EXISTS bars(j integer,k integer,t integer,raw text,primary key(j,k,t));
 CREATE TABLE IF NOT EXISTS chunks(lo integer primary key,hi integer,sha text,stamp integer);
 CREATE TABLE IF NOT EXISTS evaluations(t integer,j integer,status text,h1 integer,available integer,primary key(t,j));
 CREATE TABLE IF NOT EXISTS forecasts(id integer primary key, t integer,j integer,atr real,available integer,sealed integer,source_hash text,model_hash text,payload text,check(t<=available and available<=sealed and sealed<t+1000));
 CREATE TABLE IF NOT EXISTS labels(id integer,side integer,matured integer,recorded integer,why integer,net_r real,cost_r real,entry integer,primary key(id,side));
 CREATE TABLE IF NOT EXISTS core(k text,s text,t integer,stamp integer,seen integer,action text,payload text,primary key(k,s,t));
 CREATE TABLE IF NOT EXISTS boots(t integer primary key,pid integer,pos integer,hash text);
 """)
 for table in ['forecasts','labels','core','evaluations','chunks','bars']:
  for op in ['UPDATE','DELETE']:db.execute(f"create trigger if not exists block_{op}_{table} before {op} on {table} begin select raise(abort,'immutable');end")
 if not db.execute('select 1 from state').fetchone():db.execute("insert into state values(?,1797379200000,'')",(now(),))
 db.commit();return db
def observe_core(db,start):
 for j,uri in enumerate(uris):
  assert dbs[j].is_file()
  with contextlib.closing(sqlite3.connect(uri,uri=True,timeout=.15)) as c:
   c.execute('pragma query_only=ON')
   if j==0:
    for s in d.SY[1:3]:
     lo=db.execute("select max(t) from core where k='Impulse' and s=?",(s,)).fetchone()[0]
     for t,u,a,p in c.execute('select t,stamp,action,p from evaluations where s=? and t>=? order by t',(s,max(start,(lo or 0)-DAY))):
      if a=='signal':
       e=c.execute("select stamp,p from events where s=? and t between ? and ? and stage='decision' and json_extract(p,'$.timestamp')=?",(s,t-30*M,t,t)).fetchone()
       if not e:
        if cohort and t>=cohort:books.issue(db,'Impulse|'+s+'|'+str(t),t,'missing source seal')
        continue
       u,p=e
      db.execute("insert or ignore into core values('Impulse',?,?,?,?,?,?)",(s,t,u,now(),a,p))
     if cohort:
      for key,payload in c.execute("select t,p from events where s=? and stage='virtual_only' and t>=?",(s,max(cohort,(lo or 0)-DAY))):
       db.execute("insert or ignore into qfill values(?,?,?)",(s,key,payload))
   else:
    s=d.SY[j-1];lo=db.execute("select max(t) from core where k='K0' and s=?",(s,)).fetchone()[0]
    scan=db.execute("select max(t) from core where k='K0_scan' and s=?",(s,)).fetchone()[0]
    for t,u,p in c.execute("select t,recibido,dato from historia where clave='M15' and t>=? order by t",(max(start,(scan or 0)-DAY),)):
     db.execute("insert or ignore into core values('K0_scan',?,?,?,?,?,?)",(s,t,u,now(),'slot' if json.loads(p) else 'no_slot',p))
    if cohort:
     for t,u,p in c.execute("select t,recibido,dato from historia where clave='incompleto' and t>=?",(max(cohort,(scan or 0)-DAY),)):
      db.execute("insert or ignore into core values('K0_gap',?,?,?,?,?,?)",(s,t,u,now(),'unpriced',p))
    for t,u,p in c.execute("select t,recibido,dato from historia where clave='decision' and t>=? order by t",(max(start,(lo or 0)-DAY),)):
     db.execute("insert or ignore into core values('K0',?,?,?,?,?,?)",(s,t,u,now(),'signal' if json.loads(p) else 'no_signal',p))
def stream(db,lo,hi,extra=None):
 part=[]
 for a,b,h in db.execute('select lo,hi,sha from chunks where hi>? and lo<? order by lo',(lo,hi)):
  part.append((a,b,h))
 if extra:part.append(extra)
 prev=None;qq=[]
 for a,b,h in part:
  assert prev is None or prev==a
  p=D/'quotes'/f'{a}.npz';assert sha(p)==h
  with np.load(p,allow_pickle=False) as pack:
   xx=[pack[f'arr_{j}'].astype('i8') for j in range(4)]
   for q in xx:q[:,0]+=a
   qq.append(xx)
  prev=b
 assert part[0][0]<=lo and prev>=hi
 out=[]
 for xx in zip(*qq):
  z=np.concatenate(xx)
  l,r=z[:,0].searchsorted([lo,hi])
  out.append(tuple(np.ascontiguousarray(arr) for arr in z[l:r].T))
 return out
frame_cache=None
def mature(db,end):
 for ix,t,j,atr,sealed in db.execute('select id,t,j,atr,sealed from forecasts where t+5405000<=? and not exists(select 1 from labels where labels.id=forecasts.id)',(end,)).fetchall():
  q=stream(db,t,t+5405000)[j];s=d.SY[j]
  if not len(q[0]):continue
  y=orig.one(q,pd.DataFrame(dict(request=t,observation_id=ix,symbol=s,atr=atr,side=[1,-1])),s)
  for r in y.itertuples():
   ok=r.why>0
   if ok:assert sealed<r.entry_ms<=r.exit_ms<=end
   db.execute('insert into labels values(?,?,?,?,?,?,?,?)',(ix,r.side,int(r.exit_ms) if ok else None,now(),int(r.why),r.net_r if ok else None,r.execution_cost if ok else None,int(r.entry_ms) if ok else None))
def advance(db,w,model):
 global frame_cache
 if frame_cache is None:
  frame_cache=fast.cache(db)
  if seed:books.widen(frame_cache,seed[1])
 start,pos,chain=db.execute('select * from state').fetchone()
 p=D/'quotes'/f'{pos}.npz'
 if not p.exists():return False
 # A newly renamed NPZ may briefly remain locked by Windows. Only retry a read.
 for attempt in range(9):
  try:
   h=sha(p)
   with np.load(p,allow_pickle=False) as a:low,end,stamp=map(int,a['interval'])
   break
  except PermissionError:
   if attempt==8:raise
   time.sleep(.012)
 assert low==pos and pos<end<=stamp<=now() and end%(5*M)==0 and end-pos<=60*M
 begin=pos//(60*M)*(60*M)
 tape=stream(db,begin,end,(low,end,h))
 key=hashlib.sha256((chain+h).encode()).hexdigest()
 with db:
  for j,q in enumerate(tape):
   if not len(q[0]):continue
   for k in orig.TF:
    if pos//(k*M)==end//(k*M):continue
    for row in core.build_bars(*q,k*M):
     if pos<row[1]<=end and row[9]:
      frame_cache[j,k].append(list(map(float,row)))
      db.execute('insert into bars values(?,?,?,?)',(j,k,int(row[1]),json.dumps(list(map(float,row)),allow_nan=False)))
  hh=[len(frame_cache[j,60]) for j in range(4)]
  audit=None
  db.execute('insert into chunks values(?,?,?,?)',(low,end,h,stamp))
  if cohort and end>cohort:books.learn(db,end,stream)
  for t in range(max(pos//(5*M)+1,start//(5*M)+1)*5*M,end+1,5*M):
   started=now()
   enabled=not live or (cohort and t>cohort and pos>=t-5*M)
   preds=fast.batch(frame_cache,t,w) if enabled and max(hh)>=74 and started<t+1000 else {}
   took=now()-started
   if cohort and preds:states=paired_state(db,t)
   for j,n in enumerate(hh):
    status='warmup' if n<74 else 'late' if now()>=t+1000 else 'incomplete_or_off_session'
    if j in preds:
     atr,rec=preds[j]
     payload=json.dumps([rec],allow_nan=False)
     proposals=books.signal(db,t,j,rec,atr,states[j]) if cohort else []
     sealed=now()
     if sealed<t+1000:
      db.execute('insert into forecasts values(?,?,?,?,?,?,?,?,?)',(t*10+j,t,j,atr,stamp,sealed,key if not seed else hashlib.sha256((key+seed[0]).encode()).hexdigest(),model,payload));status='sealed'
      if cohort:
       books.store(db,proposals,sealed)
       audit=t,stamp-t,took,sealed-t
     else:status='late'
    db.execute('insert into evaluations values(?,?,?,?,?)',(t,j,status,n,stamp))
  db.execute('update state set pos=?,source_chain=?',(end,key))
  if cohort and audit and now()>=end+1000:raise RuntimeError('expired transaction')
 if audit:
  dt=now()-end
  with db:
   db.execute('insert into timing values(?,?,?,?,?)',(*audit,dt))
   if dt>=1000:books.issue(db,'seal|'+str(end),end,'late durability')
 return True
def snapshot(db,err,model):
 start,pos,chain=db.execute('select * from state').fetchone()
 feed=json.loads((D/'feed.json').read_bytes())
 scalar=lambda q:db.execute(q).fetchone()[0]
 s=dict(start=start,ms=now(),pid=os.getpid(),model_hash=model,source_chain=chain,source=feed,through=pos,boots=scalar('select count(*) from boots'),
        error=err,delay_s=round((now()-pos)/1000,1),stalled=now()-pos>365000 or now()-feed['ms']>60000,account_access=False,orders=False,
        candles={s:[scalar(f'select count(*) from bars where j={j} and k={k}') for k in orig.TF] for j,s in enumerate(d.SY)},
        status=dict(db.execute('select status,count(*) from evaluations group by status')),
        core=db.execute("select k,s,action,count(*),max(t) from core group by k,s,action").fetchall(),
        forecasts=scalar('select count(*) from forecasts'),mature_sides=scalar('select count(*) from labels where why>0'),rss_mb=psutil.Process().memory_info().rss//2**20)
 s['context']=dict(ready=bool(seed),sha=seed[0] if seed else None,prior=49 if seed else 0,since=cohort)
 if seed:
  for counts in s['candles'].values():counts[-1]+=49
  s['books']=books.stats(db)
  s['paired']=scalar('select count(*) from pair')
  s['issues']=scalar('select count(*) from issues')
  s['last_seal']=db.execute('select * from timing order by t desc limit 1').fetchone()
  js(D/'books.json',dict(updated=now(),since=cohort,books=s['books'],paired=s['paired'],issues=s['issues'],orders=False))
 js(D/'status.json',s);js(R/'prospective_status.json',s)
def run():
 assert live and 'MetaTrader5' not in sys.modules
 for key,h in json.loads((V/'runtime.json').read_bytes()).items():assert sha(V/'frozen'/key)==h
 lk=(D/'scorer.lock').open('a+b');lk.seek(0);msvcrt.locking(lk.fileno(),msvcrt.LK_NBLCK,1)
 model=sha(V/'frozen/weights1.npz');assert model==json.loads((V/'runtime.json').read_bytes())['weights1.npz']
 books.verify()
 db=open_db();books.install(db);w=load(1);start,pos,_=db.execute('select * from state').fetchone()
 with db:db.execute('insert into boots values(?,?,?,?)',(now(),os.getpid(),pos,model))
 last=0;reviewed=None;valued=None
 while not (D/'STOP').exists():
  try:
   room()
   setup(db)
   if psutil.Process().memory_info().rss>512*2**20 or (D/'stream.sqlite').stat().st_size>=192*2**20:raise MemoryError('limit')
   if advance(db,w,model):last=0;continue
   pos=db.execute('select pos from state').fetchone()[0]
   if now()-last>=15000 and abs(pos+5*M-now())>1600:
    with db:
     observe_core(db,start);mature(db,pos)
     if cohort and pos!=valued:books.settle(db,pos,stream,cohort)
    if cohort:
     valued=pos
     if reviewed!=pos//DAY and pos%DAY>=5*60*M:
      js(D/'review.json',review.review(db,cohort,pos))
      reviewed=pos//DAY
    snapshot(db,None,model);last=now()
   time.sleep(max(.04,min(2,(pos+5*M-now()-130)/1000)))
  except Exception as e:
   globals()['frame_cache']=None
   snapshot(db,str(e)[:150],model)
   if not isinstance(e,RuntimeError):(D/'last_error.txt').write_text(traceback.format_exc())
   time.sleep(6)
if __name__=='__main__':
 try:run()
 except Exception:
  (D/'fatal.txt').write_text(traceback.format_exc());raise
