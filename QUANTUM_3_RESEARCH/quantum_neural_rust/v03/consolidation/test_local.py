import sys,sqlite3,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
mem=sqlite3.connect(':memory:')
import observer03 as agent
from consolidation import books as b
from base03 import *
from competence import pick
b.verify()
agent.sqlite3=types.SimpleNamespace(connect=lambda *a,**kw:mem)
H=60*M;B0=1797379200000
def generator(seed=4711):
 rng=np.random.default_rng(seed)
 for m in [0,1,2,3]:
  ts=np.array([B0+u*DAY+k*M*5+H for u in range(8) for k in range(80)])
  mt=ts+rng.integers(1,H,len(ts))
  act=rng.choice([-1,0,1],size=(len(ts),3))
  pay=rng.standard_normal(act.shape)*.1
  pay[:,m%3]+=.6
  if m==3:pay[:]=0
  pay[act==0]=0
  days=sorted(set(ts//DAY));clean=set(days)-{days[4]}
  res=pick(ts,days,clean,mt,pay,act)
  for i in [0,1,52,200,430,471,490,576,635]:
   t=ts[i];ok=sorted(clean&{u for u in days if u<t//DAY})[-20:]
   def rows(indices):return [(int(ts[k]),b.dumps(pay[k].tolist()),b.dumps(act[k].tolist()),int(mt[k])) for k in indices]
   long=(len(ok),rows(np.flatnonzero(np.isin(ts//DAY,ok))))
   recent=rows([k for k in np.lexsort((ts,mt)) if mt[k]<t][-50:])
   y=b.decide_p3(t,long,recent)
   z=res.iloc[i]
   for k,v in y.items():
    if k not in ['long','recent']:assert z[k]==v,(z,k,v)
    else:np.testing.assert_allclose(v,[z[q+('_R20' if k=='long' else '_R50')] for q in models])
 print('PASS exact P3 against competence.pick. 36 states, missing day, switches, ties, late maturity')
def run():
 generator()
 with tempfile.TemporaryDirectory(dir=S) as tmp:
  agent.D=Path(tmp);(agent.D/'quotes').mkdir()
  t=B0+128*H;agent.now=lambda:t-1
  c=agent.open_db();b.install(c);b.install(c);w=load(1)
  c.execute('insert into rollout values(1,?,?,?)',(t-40*M,'test','test'))
  agent.cohort=t-40*M
  if '--fixture' in sys.argv:
   print('Small book fixture only. Neural inference verified separately.')
   agent.fast.batch=lambda *args:{j:(400.,{k+'_side':0 for k in models}) for j in range(4)}
  def push(i,clock):
   start=B0+i*H;agent.now=lambda:clock
   ms=np.arange(0,H,5000,dtype='i4')
   px=(250000+350*np.sin((start-B0+ms.astype(float))/1.9e5)).astype('i4')
   src=np.stack([ms,px,px+1],1)
   np.savez(agent.D/'quotes'/f'{start}.npz',*[src]*4,interval=np.array([start,start+H,start+H+60],'i8'))
   assert agent.advance(c,w,'synthetic')
  for i in range(127):push(i,t-1)
  push(127,t+180)
  n=lambda tbl:c.execute('select count(*) from '+tbl).fetchone()[0]
  assert n('forecasts')==4 and n('choices')==20
  # Opposing experts share a prediction, never a side-specific execution.
  rec={m+'_side':s for m,s in zip(models,[1,-1,1])}
  proposals=b.signal(c,t+5*M,3,rec,400,(0,[]))
  assert len(set(x[1] for x in proposals))==2 and len(proposals)==5
  b.store(c,proposals,t+5*M+200)
  agent.frame_cache=None
  assert not agent.advance(c,w,'synthetic')
  for i in [128,129]:push(i,B0+(i+1)*H+2000)
  agent.mature(c,t+2*H);agent.mature(c,t+2*H)
  print('Counts',[(q,n(q)) for q in ('forecasts','labels','scores','pair')],c.execute('select why,count(*) from scores group by why').fetchall())
  assert n('forecasts')==4 and n('labels')==8 and n('scores')==8 and n('pair')==4
  for a,m,l,k in c.execute('select l.net_r,l.matured,s.r,s.mature from labels l join scores s using(id,side)'):
   assert abs(a-l)<1e-10 and m==k
  assert not c.execute('select 1 from forecasts f join labels l using(id) where l.entry<=f.sealed or l.recorded<l.matured').fetchall()
  print('PASS isolated bars/decisions/abstentions, maturity, paired outcomes match original, restart, late windows')
  u=t+10*M
  for book in b.ARMS[1:]:
   if book=='Hybrid':continue
   b.store(c,[(book,'N|syn',u,u,0,1,'propose',b.dumps(dict(atr=300)))],u+110)
  b.store(c,[('Hybrid','N|syn',u,u,0,1,'propose',b.dumps(dict(atr=300)))],u+110)
  q=agent.stream(c,u,u+M)
  assert b.run_barrier(q[3],3,u,1,200)['why']==-1
  a=int(q[0][2][1]);x=int(q[1][2][1])
  for s,lag in [(d.SY[0],200),(d.SY[1],1200)]:
   c.execute('insert into core values(?,?,?,?,?,?,?)',('K0',s,u,u+lag,u+2000,'signal',b.dumps([1,'I',u,a,a-200,a+300,0])))
  v=dict(setup=t,timestamp=u,instrument=d.SY[1],strategy='IMPULSE',side=1,arm='base',atr=200,stop_ref=x-210)
  c.execute('insert into core values(?,?,?,?,?,?,?)',('Impulse',d.SY[1],u,u+100,u+150,'signal',b.dumps(v)))
  c.execute('insert into qfill values(?,?,?)',(d.SY[1],t,'{"reason":""}'))
  for horizon in [u+M,t+2*H,t+2*H]:b.settle(c,horizon,agent.stream,t-40*M)
  assert n('issues')==1
  assert n("choices where action='late_source'")==2
  assert n("executions where ref='N|syn'")==5
  assert n("executions where ref like 'K0|%'")==2
  assert n("executions where ref like 'Impulse|%'")==2,c.execute('select ref,reason from resolved').fetchall()
  assert n("executions where book='Hybrid' and code=-2")>=1
  assert n("results where ref='N|syn'")>=4
  assert n("resolved where ref like 'N|"+str((t+5*M)*10+3)+"|%'")==2
  assert n('equity')>0
  a=b.stats(c);print(a)
  for stmt in ['delete from results','update forecasts set sealed=t+2','delete from choices']:
   try:c.execute(stmt)
   except sqlite3.IntegrityError:continue
   raise AssertionError('immutable')
  print('PASS six books, timing, shared marks, SL/TP, commission, no duplicates, US limits, immutable seals')
  assert 'MetaTrader5' not in sys.modules
  try:__import__('MetaTrader5')
  except PermissionError:pass
  else:raise AssertionError()
  print('PASS API denied')
  from consolidation.review import primary,stats,review
  assert review(c,t-40*M,t+DAY)['promote']==False
  st={k:stats([(i,1.+(k in ['P3','Hybrid']),.1) for i in range(120) for _ in range(2)],120,[(0,480.,0.,480. if k in ['P3','Hybrid'] else 240.)]) for k in b.ARMS}
  dates=[i*7//5 for i in range(120)]
  assert all(r['conclusion']=='insufficient' for r in primary(st,dates,.89))
  assert all(r['holm']<.05 and r['low']==2 for r in primary(st,dates,.95))
  print('PASS minimum evidence, review gates, joint bootstrap, Holm')
if __name__=='__main__':run()
