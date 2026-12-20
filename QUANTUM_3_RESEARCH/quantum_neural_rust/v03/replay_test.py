import sqlite3, tempfile
mem=sqlite3.connect(':memory:')
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
import observer03 as agent
agent.sqlite3=types.SimpleNamespace(connect=lambda *a,**k:mem)
with tempfile.TemporaryDirectory(dir=S) as tmp:
 agent.D=Path(tmp)
 begin=1797379200000
 # Artificial timeline, short immutable records. Keep data outside the running observer.
 test_at=begin+128*60*M
 assert schedule(test_at//DAY)[0]
 agent.now=lambda:test_at-1
 c=agent.open_db();ww=load(1)
 (agent.D/'quotes').mkdir()
 def push(t,h,clock):
  agent.now=lambda:clock
  ticks=np.arange(0,h,5000,dtype='i4')
  px=(250000+350*np.sin((t-begin+ticks.astype(float))/1.9e5)).astype('i4')
  src=np.stack([ticks,px,px+1],1)
  np.savez(agent.D/'quotes'/f'{t}.npz',*[src]*4,interval=np.array([t,t+h,t+h+60],'i8'))
  if clock==test_at+180:
   start=time.perf_counter()
   agent.now=lambda:clock+int(1000*(time.perf_counter()-start))
  assert agent.advance(c,ww,'synthetic')
 for i in range(127):push(begin+i*60*M,60*M,test_at-1)
 st=time.perf_counter()
 push(test_at-60*M,60*M,test_at+180)
 print('synthetic full M5 scoring for four instruments, ms',round((time.perf_counter()-st)*1000))
 assert c.execute('select count(*) from forecasts').fetchone()[0]==4
 assert not agent.advance(c,ww,'synthetic')
 for q, in c.execute('select payload from forecasts'):
  x=json.loads(q)[0];assert all(m+'_side' in x for m in models)
 assert not c.execute('select 1 from labels').fetchone()
 for i in range(2):push(test_at+i*60*M,60*M,test_at+(i+1)*60*M+2500)
 assert c.execute('select count(*) from forecasts').fetchone()[0]==4
 agent.mature(c,test_at+120*M);agent.mature(c,test_at+120*M)
 assert c.execute('select count(*) from labels where why>0').fetchone()[0]==8
 assert not c.execute('select 1 from forecasts f join labels l using(id) where l.entry<=f.sealed or l.recorded<l.matured').fetchall()
 print('PASS synthetic only. 4 snapshots x V1 N1 Logit. 8 paired side labels. Late windows rejected. Replay idempotent.')
 c.close()
from research.parity import BARS
bank=bank_at()
count=0;mx=0
tt=pd.read_parquet(B/'scores.parquet',filters=[('part','=','external'),('fold','=',1),('sym','=',1)],columns=['request']).request
data={(j,k):f[BARS].to_numpy('f8') for j in range(4) for k,f in bank[j].items()}
for t in tt.iloc[::1402]:
 raw={q:arr[:arr[:,1].searchsorted(t,side='right')] for q,arr in data.items()}
 r=agent.fast.batch(raw,int(t),ww)
 for j in range(4):
  a=features_at(bank,t,j)
  if a is None:assert j not in r;continue
  count+=1
  u=predict(a,bank[j],ww).iloc[0];assert j in r and r[j][0]==a.atr.iloc[0]
  for k in models:
   for s in sides:
    mx=max(mx,abs(r[j][1][k+'_'+s]-u[k+'_'+s]))
   assert decide(u[[k+'_buy',k+'_sell']].values[None])[0]==r[j][1][k+'_side']
print('Fast path windows with all 3 models',count,'max absolute EV difference',mx)
assert count>=20 and mx<.00001
