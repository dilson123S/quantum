"""Caso sintético en la instalación de investigación, sin lecturas de las decisiones prospectivas."""
import sys,sqlite3,tempfile,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import forward as fw
import numpy as np
def require_refusal(fn):
 try:fn()
 except AssertionError:return
 raise RuntimeError('contraste aceptado indebidamente')
u=86400000+1500000
cut=dict(from_ms=u-2,cursor=u-300000)
key=fw.seal['files']['weights1.npz']
def synthetic(last,exp,clock,delay):
 c=sqlite3.connect(':memory:');c.row_factory=sqlite3.Row
 c.executescript('''
 create table state(pos);
 create table choices(book,ref,origin,request,j,side,stamp,action,spec);
 create table forecasts(id,t,j,model_hash,sealed,available,payload);
 create table timing(t,commit_ms);
 create table pending(ref,data);
 create table resolved(ref,reason,data);
 create table issues(ref,t,reason);
 create table chunks(lo,hi,hh,rec);
 create table evaluations(t,status);
 ''')
 c.execute('insert into state values(?)',(u+300000,))
 c.execute('insert into chunks values (?,?,?,?)',(u,u+300000,last,u+300001))
 c.execute('insert into timing values (?,?)',(u,delay))
 c.execute('insert into forecasts values (?,?,?,?,?,?,?)',(u*10,u,0,key,u+200,u+100,json.dumps([dict(V1_buy=.01,V1_sell=.01,V1_side=0,Logit_buy=.12,Logit_sell=-.5,Logit_side=1)])))
 c.execute('insert into choices values (?,?,?,?,?,?,?,?,?)',('Hybrid','excluded',u-600000,u-600000,0,0,u-599999,'abstain','{}'))
 for book,agent,side in [('P3',exp,1),('Hybrid','V1',0)]:
  ref=f'N|{u*10}|{side}'
  cfg=dict(atr=100,forecast=u*10,expert=agent)
  if book=='P3':
   cfg.update(selection=dict(expert=agent,pair_last=clock,session_last=u-100,days20=5,blocks20=5,n50=50,blocks50=5,best_active=5,long=[0.,.05,.11],recent=[.01,.02,.05]))
  c.execute('insert into choices values (?,?,?,?,?,?,?,?,?)',(book,ref,u,u,0,side,u+200,'propose' if side else 'abstain',json.dumps(cfg)))
  if side:
   cfg=dict(j=0,request=u,side=side,entry_ms=u+1050,entry=300000,sl=299900,tp=300150,expiry=u+3600000,fee=9)
   c.execute("insert into pending values (?,?)",(ref,json.dumps(cfg)))
 return c
with tempfile.TemporaryDirectory(dir=fw.L) as d:
 root=Path(d)
 fw.P=root/'prospective';fw.B=fw.P/'input';fw.F=root/'synthetic';fw.R=root/'results'
 for p in [fw.B,fw.R,fw.F/'quotes']:p.mkdir(parents=True)
 fw.save(fw.F/'feed.json',dict(source='Deriv-Demo',capability='read quotes only'))
 fw.save(fw.F/'status.json',dict(orders=False,account_access=False,model_hash=key,error=None,stalled=False))
 tick=fw.F/'quotes'/f'{u}.npz'
 np.savez(tick,arr_0=np.array([[1050,299990,300000],[2000,300160,300170]]),interval=np.array([u,u+300000,u+300001]))
 h=fw.sha(tick)
 def run(expert='Logit',when=u-1,delay=300):
  fw.conn=lambda:synthetic(h,expert,when,delay)
  fw.prepare(cut)
  return fw.read(fw.P/'prepared.json')
 x=run()
 assert x['counts']=={'HybridP3':1,'HybridV1':1} and x['experts']=={'Logit':1}
 assert len(x['ids'])==1 and next(iter(x['expected'].values()))[0]==8
 assert len((fw.B/'jobs.txt').read_text().splitlines())==1
 assert run()==x
 require_refusal(lambda:run(expert='V1'))
 require_refusal(lambda:run(when=u))
 assert not run(delay=1000)['ids']
 fw.save(fw.P/'last.json',x)
 require_refusal(lambda:run(delay=1000))
 fw.save(fw.F/'feed.json',dict(source='Real',capability='read quotes only'))
 require_refusal(run)
 print('OK synthetic P3, V1 abstains, missing/late/future/altered evidence, cutoff, account identity')

