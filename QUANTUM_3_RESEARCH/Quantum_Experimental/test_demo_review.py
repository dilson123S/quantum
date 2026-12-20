import sys,sqlite3,tempfile,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from demo_review import test_plan,reserve_review,ROOT,TERMS,FROZEN
assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
same=dict(login='222',terminal='synthetic2',data_dir='isolated2',server='Deriv-Demo',group='virtual')
p=dict(same,primary_login='111',primary_terminal='synthetic1',primary_data_dir='isolated1',book='HybridP3',mode='review',policy='Flexible',cut=1)
a=dict(same,emergency_ok=True,paused=False,mode='demo',currency='USD',hedging=True,authenticated=True,single_coordinator=True,inventory_ok=True,pending=False,orders=0,unknown=False,foreign=False,spec=TERMS['XAUUSD'],group_verified=True,fee_verified=True,margin_verified=True,cost_per_lot=9,financing=0,source_current=True,bracket_intact=True,clock_ok=True,no_gaps=True,boot=1,active=[],day_stop=False,dd_stop=False,balance=10000,equity=10000,opening=10000,peak=10000,streak=0,free=10000,margin_lot=375,stop_lot=109)
s=dict(id='1',book='HybridP3',symbol='XAUUSD',origin=300000,request=300000,side=1,sealed=300250,commit=300300,expiry=3900000,reference=300000,proof_ok=True,fresh_plan=True,sl=299900,tp=300150,strategy='Z_NEURAL',model=FROZEN,expert='Logit',selector_verified=True,buy=.12,sell=-.4,atr=100)
q=dict(now=301100,source=301000,bid=299990,ask=300000)
r=test_plan(p,a,s,q)
assert not r['orders'] and not r['authorized'] and float(r['reference_lots'])==.22
assert test_plan(dict(p,book='HybridV1'),a,dict(s,book='HybridV1',expert='V1'),q)['orders']==False
active=dict(owned=True,protected=True,symbol='XAUUSD',id='2',key='XAUUSD|1|1',risk=24,pnl=0)
test_plan(p,dict(a,active=[active]),s,q)
instrument='US Tech 100'
ind=dict(a,spec=TERMS[instrument],cost_per_lot=.02,stop_lot=10.02,margin_lot=62.5)
si=dict(s,symbol=instrument,reference=2500000,atr=1000,sl=2499000,tp=2501500)
qi=dict(q,bid=2499980,ask=2500000)
assert float(test_plan(p,ind,si,qi)['risk'])<=25
n=0
def reject(*args):
 global n
 try:test_plan(*args)
 except ValueError:n+=1;return
 raise AssertionError('rejection missing')
for k,bad in dict(login='111',terminal='synthetic1',data_dir='isolated1',mode='real',server='Deriv',hedging=False,currency='EUR',group_verified=False,single_coordinator=False,active=[active,active],unknown=True,orders=1,pending=True,foreign=True,inventory_ok=False,spec={},margin_verified=False,margin_lot=1,stop_lot=50,fee_verified=False,cost_per_lot=0,free=.1,source_current=False,bracket_intact=False,clock_ok=False,no_gaps=False,day_stop=True,dd_stop=True,paused=True,emergency_ok=False,boot=300500,peak=11500,opening=10700).items():
 reject(p,dict(a,**{k:bad}),s,q)
for k,v in dict(expert='P1',proof_ok=False,commit=301500,selector_verified=False,buy=.05,model='bad',reference=299990,sl=299700,tp=300300).items():reject(p,a,dict(s,**{k:v}),q)
for k,v in dict(now=306000,source=300200,bid=300010).items():reject(p,a,s,dict(q,**{k:v}))
reject(p,dict(a,active=[dict(active,key=r['key'])]),s,q)
reject(p,dict(ind,active=[dict(active,symbol=instrument,risk=24.5)]),si,qi)
with tempfile.TemporaryDirectory(dir=ROOT) as d:
 f=Path(d)/'synthetic.db'
 db=sqlite3.connect(f);reserve_review(db,r);db.close()
 db=sqlite3.connect(f)
 for dup in [r,dict(r,id='second'),dict(r,key='other')]:
  try:reserve_review(db,dup)
  except sqlite3.IntegrityError:n+=1
  else:raise AssertionError('repeated')
 assert db.execute('select count(*) from review').fetchone()[0]==1
 db.close()
print(n,'negative checks, four valid synthetic plans, no order capability')

