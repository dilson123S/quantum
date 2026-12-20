"""Local V03 append-only virtual books. Never import a terminal or reopen a decision."""
from base03 import *
from competence import disjoint,summary
from research.parity import COL
from simulation.execution_engine import admit
P=V/'consolidation'
ARMS=['Core',*models,'P3','Hybrid']
def dumps(x):return json.dumps(x,separators=(',',':'),allow_nan=False,default=lambda x:x.item())
def now():return time.time_ns()//1000000
def verify():
 for k,h in json.loads((P/'seal.json').read_bytes())['hash'].items():
  assert sha((P/'pre' if k=='observer03.py' else V)/k)==h,k
def context(path):
 a=json.loads(path.read_bytes())
 digest=sha(path)
 assert digest==json.loads((path.parent/'evidence/context_audit.json').read_bytes())['context_sha']
 assert a['context_only'] and a['tf']==60 and a['end']==1797379200000 and len(a['bars'])==4
 for b in a['bars']:
  assert len(b)==49 and all(r[1]==r[0]+60*M and r[1]<=a['end'] and r[9]==1 and r[6]>0 for r in b)
  assert all(r[1]<=s[0] for r,s in zip(b,b[1:]))
 return digest,a['bars']
def install(c):
 c.executescript("""
 create table if not exists rollout(id integer primary key check(id=1),start integer,context text,design text);
 create table if not exists scores(id integer,side integer,mature integer,recorded integer,why integer,r real,primary key(id,side));
 create table if not exists pair(id integer primary key,t integer,j integer,mature integer,actions text,pay text);
 create index if not exists last_pairs on pair(j,mature,t);
 create table if not exists choices(book text,ref text,origin integer,request integer,j integer,side integer,stamp integer,action text,spec text,primary key(book,ref));
 create table if not exists timing(t integer primary key,capture integer,infer integer,seal integer,commit_ms integer);
 create table if not exists pending(ref text primary key, data text);
 create table if not exists resolved(ref text primary key,recorded integer,reason text,data text);
 create table if not exists executions(book text,ref text,code integer,fill integer,price integer,lots real,risk real,margin real,sl integer,tp integer,detail text,primary key(book,ref));
 create table if not exists results(book text,ref text,closed integer,net real,r real,why integer,detail text,primary key(book,ref));
 create table if not exists issues(ref text primary key,t integer,reason text);
 create table if not exists qfill(s text,t integer,p text,primary key(s,t));
 create index if not exists by_j on evaluations(j,t);
 create index if not exists by_t on forecasts(j,t);
 create table if not exists equity(book text,ref text,ts integer,lo real,hi real,dd real,final real,primary key(book,ref,ts));
 """)
 for tbl in 'rollout scores pair choices timing resolved executions results issues qfill equity'.split():
  for op in ['update','delete']:c.execute(f"create trigger if not exists immutable_{tbl}_{op} before {op} on {tbl} begin select raise(abort,'immutable');end")
 c.commit()
def start(c,seed):
 stamp=now();h=sha(P/'protocol.json')
 with c:c.execute('insert or ignore into rollout values(1,?,?,?)',(stamp,seed,h))
 t,a,b=c.execute('select start,context,design from rollout').fetchone()
 assert (a,b)==(seed,h)
 return t
def widen(frames,ctx):
 for j,rows in enumerate(ctx):
  z=frames[j,60]
  assert not z or z[0][0]>=rows[-1][1]
  z[:0]=rows
def issue(c,key,t,why):c.execute('insert or ignore into issues values(?,?,?)',(key,t,why))
def decide_p3(t,active,short):
 # Identical reduction to competence.pick on the prefix for this decision.
 days,long_rows=active
 def unpack(rows):
  return np.array([x[0] for x in rows],dtype='i8'),np.array([json.loads(x[1]) for x in rows]),np.array([json.loads(x[2]) for x in rows])
 tl,pl,al=unpack(long_rows)
 s,n,act=summary(np.arange(len(tl)),tl,pl,al)
 best=int(s.argmax());tv,pv,av=unpack(short);ne=disjoint(tv)
 prev=max((x[3] for x in short),default=0);end=max((x[3] for x in long_rows),default=0)
 assert max(prev,end)<t
 z=tv//DAY;u=np.unique(z)
 r=np.mean([pv[z==b].mean(0) for b in u],0) if len(u) else np.zeros(3)
 ok=days>=5 and n>=5 and len(tv)==50 and ne>=5 and act[best]>=5
 use=ok and best>0 and s[best]>max(0,s[0]) and r[best]>r[0] and (s==s[best]).sum()==1
 return dict(expert=models[best if use else 0],status='switch' if use else 'reference' if ok else 'unknown',
   pair_last=prev,session_last=end,n50=len(tv),days20=days,blocks20=n,best_active=int(act[best]),blocks50=ne,days50=len(u),long=s.tolist(),recent=r.tolist())
def active_days(c,j,day,start):
 clean=[]
 for k in range(day-1,start//DAY,-1):
  cal=schedule(k)
  if not cal[0]:continue
  lo=k*DAY;hi=lo+DAY
  count,late=c.execute("""select count(*),sum(status in ('late','warmup')) from evaluations where j=? and t>=? and t<?""",(j,lo,hi)).fetchone()
  if count!=288 or late:continue
  if c.execute('select 1 from issues where t>=? and t<? and ref like ?',(lo,hi,'N'+str(j)+'|%')).fetchone():continue
  n,ok=c.execute("""select count(*),sum(case when why=-2 then 1 else 0 end) from forecasts f left join scores using(id) where f.j=? and f.t>=? and f.t<?""",(j,lo,hi)).fetchone()
  if n and ok==0 and n==2*c.execute('select count(*) from forecasts where j=? and t>=? and t<?',(j,lo,hi)).fetchone()[0]:
   clean.append(k)
   if len(clean)==20:break
 a=[]
 for k in reversed(clean):
  a.extend(c.execute("select t,pay,actions,mature from pair where j=? and t>=? and t<? order by t",(j,k*DAY,(k+1)*DAY)))
 return len(clean),a
def signal(c,t,j,rec,atr,state):
 rear=c.execute('select t,pay,actions,mature from pair where j=? and mature<? order by mature desc,t desc limit 50',(j,t)).fetchall()[::-1]
 skill=decide_p3(t,state,rear)
 jobs=[]
 for m,expert in [*(zip(models,models)),('P3',skill['expert']),('Hybrid','V1')]:
  side=int(rec[expert+'_side'])
  x=dict(expert=expert,atr=atr,forecast=t*10+j)
  if m=='P3':x['selection']=skill
  jobs.append((m,f'N|{t*10+j}|{side}',t,t,j,side,'propose' if side else 'abstain',dumps(x)))
 return jobs
def store(c,jobs,sealed):
 c.executemany('insert into choices values(?,?,?,?,?,?,?,?,?)',[(*v[:6],sealed,*v[6:]) for v in jobs])
def run_barrier(q,j,t,side,atr=0,sl=0,tp=0,expiry=None):
 a=d.contracts[d.SY[j]];v=np.zeros((1,15))
 v[0,:7]=[t,side,sl,tp,expiry or t+60*M,a['fee_ticks'],1000]
 if atr:v[0,10:12]=[max(1,np.floor(atr+.5)),a['level']]
 row=core.resolve_barriers(*q,v)[0] if len(q[0]) else [0.]
 return {k:float(x) for k,x in zip(COL,row) if np.isfinite(x)}
def learn(c,end,reader):
 todo=c.execute("""select id,t,j,atr,payload,sealed from forecasts f where t>= (select start from rollout) and t+6000< ? and
 (select count(*) from scores s where f.id=s.id)<2 order by t""",(end,)).fetchall()
 if not todo:return
 tape=reader(c,todo[0][1],end)
 for ix,t,j,atr,p,sealed in todo:
  for side in [1,-1]:
   if c.execute('select 1 from scores where id=? and side=?',(ix,side)).fetchone():continue
   r=run_barrier(tape[j],j,t,side,atr);w=int(r['why'])
   if w==-2 and end<=t+61*M:continue
   if w>0:assert sealed<r['entry_ms']<=r['exit_ms']<end
   c.execute('insert into scores values(?,?,?,?,?,?)',(ix,side,r.get('exit_ms'),now(),w,r.get('net_r')))
   if w in (-2,0):issue(c,f'N{j}|{t}',t,'censored_path' if w==-2 else 'missing_fill_quote')
  rows=c.execute('select mature,r from scores where id=? and why>0 order by side desc',(ix,)).fetchall()
  if len(rows)==2:
   rec=json.loads(p)[0];acts=[int(rec[m+'_side']) for m in models]
   c.execute('insert into pair values(?,?,?,?,?,?)',(ix,t,j,max(x[0] for x in rows),dumps(acts),dumps([rows[int(a<0)][1] if a else 0 for a in acts])))

def core_rows(c,start):
 for kind,s,t,u,a,p in c.execute("""select k,s,t,stamp,action,payload from core x where t>=? and not exists
  (select 1 from choices where book='Core' and ref=x.k||'|'||x.s||'|'||x.t) order by t""",(start,)).fetchall():
  ref=f'{kind}|{s}|{t}';j=d.SY.index(s);r=json.loads(p);side=0;req=t;when=t;act=a
  if kind=='K0_gap':issue(c,ref,t,'native incomplete')
  if a=='signal':
   if kind=='Impulse':
    req=r['timestamp'];when=r['setup'];side=r['side']
    assert req==t and r['instrument']==s and r['strategy']=='IMPULSE'
   else:side,_,req,_,_,_,_=r
   assert side in [-1,1]
   if when<start:act='prior_setup'
   elif u<req or u>=req+1000:
    act='late_source';issue(c,ref,t,'Core not sealed in time')
   else:act='propose'
  store(c,[(b,ref,when,req,j,side,act,dumps(dict(native=r,source=kind))) for b in ('Core','Hybrid')],u)
def value(c,ref,t,j,side,p,origin,end,reader):
 cfg=json.loads(p);s=d.SY[j];fee=d.contracts[s]['fee_ticks']
 horizon=t+60*M;sl=tp=0;atr=cfg.get('atr',0)
 if ref.startswith('Impulse|'):
  native=c.execute('select p from qfill where s=? and t=?',(s,origin)).fetchone()
  if not native:return 'missing_native_fill',{}
  reason=json.loads(native[0])['reason']
  if reason in ['late_seal_or_interruption','occupied']:return reason,{}
  horizon=t+91*M
 if ref.startswith('K0|'):
  horizon=origin+240*M
  _,_,_,expected,sl,tp,_=cfg['native']
  assert min(sl,tp)>0
 q4=reader(c,t-M,min(end,horizon+M+1));q=q4[j]
 if ref.startswith('Impulse|'):
  a=admit(cfg['native'],q)
  if a['reason']:return a['reason'],{}
  sl,tp,horizon=a['stop_loss'],a['take_profit'],a['expiry']
  assert fee==a['fee']
 b=run_barrier(q,j,t,side,atr,sl,tp,horizon);w=b['why']
 if w in (-1,0):return ('no_quote' if not w else 'contract'),b
 assert w in (-2,1,2,3) and t+1000<=b['entry_ms']<=t+6000
 if ref.startswith('K0|') and expected!=b['entry']:return 'price_mismatch',b
 if ref.startswith('Impulse|'):assert b['entry']==a['entry'] and b['entry_ms']==a['entry_time']
 marks=[]
 for times,bid,ask in q4:
  k=times.searchsorted(b['entry_ms'],'right')-1
  marks.extend([int(bid[k]),int(ask[k])] if k>=0 else [None,None])
 b.update(j=j,request=t,fee=fee,marks=marks,expiry=horizon,side=side)
 if w>0:
  b['net_ticks']=side*(b['exit']-b['entry'])-fee
  assert abs(b['net_ticks']-(b['gross_ticks']-b['spread_ticks']-b['cap_ticks']-fee))<1e-8
  return 'mature',b
 return ('pending' if end<=horizon+M else 'censored'),b
def refresh(c,end,reader):
 todo=c.execute("""select ref,request,j,side,min(spec),origin from choices a where action='propose'
  and request+6000<? and not exists(select 1 from resolved where ref=a.ref) group by ref,request,j,side,origin order by request,ref""",(end,)).fetchall()
 for ref,t,j,side,p,orig_t in todo:
  why,x=value(c,ref,t,j,side,p,orig_t,end,reader)
  if why=='pending':
   c.execute('insert or ignore into pending values(?,?)',(ref,dumps(x)));continue
  if why in ('missing_native_fill','no_quote','price_mismatch','late_seal_or_interruption','censored'):issue(c,ref,t,why)
  c.execute('delete from pending where ref=?',(ref,))
  c.execute('insert into resolved values(?,?,?,?)',(ref,now(),why,dumps(x)))
def replay(c,book):
 rows=c.execute("""select a.ref,coalesce(z.reason,'pending'),coalesce(z.data,y.data),a.stamp from choices a left join resolved z using(ref) left join pending y using(ref)
 where a.book=? and a.action='propose' and (z.reason in ('mature','censored') or y.ref is not null)
 order by request,case when a.ref like 'K0|%' then 0 when a.ref like 'Impulse|%' then 1 else 2 end,a.j,a.ref""",(book,)).fetchall()
 if not rows:return []
 jobs=[];marks=[];xx=[]
 for ref,why,p,u in rows:
  b=json.loads(p);j=b['j'];cfg=d.contracts[d.SY[j]]
  assert u<b['entry_ms']
  jobs.append([b['request'],b['entry_ms'],b.get('exit_ms',b['expiry'] if why=='censored' else 9000000000000),j,b['entry'],b['sl'],b['fee'],b.get('net_ticks',0),*[cfg[k] for k in ['contract','min','step','max','leverage']]])
  marks.append(b['marks']);xx.append(b)
 y=core.simulate_portfolio(np.asarray(jobs,'f8'),np.asarray(marks,'f8'))
 closed=[];admitted=[]
 for (ref,why,p,_),b,a in zip(rows,xx,y):
  code,cash,eq,lots,risk,margin,net,total,us,base=a
  if code==1:
   assert risk<=base*.0025+1e-8 and total<=base*.005+1e-8 and us<=base*.0025+1e-8
   admitted.append((ref,b,lots,net,why))
  prior=c.execute('select code,lots,risk from executions where book=? and ref=?',(book,ref)).fetchone()
  if prior and not np.allclose(prior,[code,lots,risk],rtol=0,atol=1e-8):
   issue(c,book+'|'+ref,b['request'],'changed order or missing native decision');raise ValueError('prior allocation mismatch')
  detail=dumps(dict(cash=cash,equity=eq,base=base,total=total,us=us,fee=b['fee'],bid=b['bid'],ask=b['ask']))
  c.execute('insert or ignore into executions values(?,?,?,?,?,?,?,?,?,?,?)',(book,ref,int(code),int(b['entry_ms']),int(b['entry']),lots,risk,margin,int(b['sl']),int(b['tp']),detail))
  if code==1 and why=='mature':
   scale=lots*d.contracts[d.SY[b['j']]]['contract']*.01
   assert abs(net-b['net_ticks']*scale)<1e-8
   c.execute('insert or ignore into results values(?,?,?,?,?,?,?)',(book,ref,int(b['exit_ms']),net,b['net_r'],int(b['why']),dumps({k:b[k]*scale for k in ['gross_ticks','fee','spread_ticks','cap_ticks']})))
 return admitted
def floating(c,book,positions,end,reader):
 # Compute exact portfolio path for closed, non-overlapping groups. Keep unresolved groups pending.
 group=[];edge=0
 def save(g):
  if not g or any(x[4]!='mature' for x in g):return
  lo=min(int(x[1]['entry_ms']) for x in g);hi=max(int(x[1]['exit_ms']) for x in g)
  if c.execute('select 1 from equity where book=? and ts=?',(book,lo)).fetchone():return
  tape=reader(c,lo,hi+1);paths=[]
  for ref,b,lots,net,reason in g:
   j=b['j'];t,bid,ask=tape[j]
   a=np.flatnonzero((t==b['entry_ms'])&(bid==b['bid'])&(ask==b['ask']))[0]
   z=np.flatnonzero((t==b['exit_ms'])&(bid==b['exit_bid'])&(ask==b['exit_ask'])&(np.arange(len(t))>=a))[0]
   q=bid if b['side']==1 else ask
   v=((q[a:z+1]-b['entry'])*b['side']-b['fee'])*lots*d.contracts[d.SY[j]]['contract']*.01
   v[-1]=net;paths.append((t[a:z+1],np.diff(v,prepend=0)))
  ix=np.concatenate([x[0] for x in paths]).argsort(kind='stable')
  path=np.r_[0,np.cumsum(np.concatenate([x[1] for x in paths])[ix])]
  assert abs(path[-1]-sum(x[3] for x in g))<1e-6
  c.execute('insert into equity values(?,?,?,?,?,?,?)',(book,g[0][0],lo,float(path.min()),float(path.max()),float((np.maximum.accumulate(path)-path).max()),float(path[-1])))
 for row in sorted(positions,key=lambda x:x[1]['entry_ms']):
  b=row[1]
  if b['entry_ms']>edge:
   save(group);group=[];edge=0
  group.append(row);edge=max(edge,b.get('exit_ms',end if row[-1]=='pending' else b['expiry']))
 save(group)
def settle(c,end,reader,start):
 core_rows(c,start)
 refresh(c,end,reader)
 for book in ARMS:floating(c,book,replay(c,book),end,reader)
def stats(c):
 res={}
 for b in ARMS:
  scalar=lambda q:c.execute(q,(b,)).fetchone()[0]
  n,net,r=c.execute('select count(*),sum(net),avg(r) from results where book=?',(b,)).fetchone()
  bal=peak=dd=0
  for lo,hi,dip,final in c.execute('select lo,hi,dd,final from equity where book=? order by ts',(b,)):
   dd=max(dd,dip,peak-bal-lo);peak=max(peak,bal+hi);bal+=final
  res[b]=dict(decisions=scalar('select count(*) from choices where book=?'),actions=dict(c.execute('select action,count(*) from choices where book=? group by action',(b,))),
    admitted=scalar('select count(*) from executions where book=? and code=1'),closed=n,net=net,mean_R=r,dd_tick_completed_groups=dd if n else None)
 return res
