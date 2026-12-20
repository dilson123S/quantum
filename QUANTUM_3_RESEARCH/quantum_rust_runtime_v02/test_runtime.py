import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
from incident import *
from execution_risk_engine.risk_reservation import Journal
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from tempfile import TemporaryDirectory
def rejects(fn,reason):
 try:fn()
 except (ValueError,sqlite3.IntegrityError) as e:
  assert reason in str(e),e
  return
 raise AssertionError('unsafe '+reason)
def run():
 incident();tests=[]
 def ok(name,cond,detail=''):
  assert cond,name
  tests.append(dict(test=name,passed=True,evidence=str(detail)))
 cap=D('24.93755');e=D('7318.94');sl=D('7328.29');tp=D('7304.99')
 def size(res=36,limit=cap,fees=cost,free=9000):
  return solve(sp,-1,e,sl,tp,limit,c,res,fees,free=free,spread_ticks=36)
 for b in [0,1,2,5,36,50,100]:
  v=size(b)
  grid=[k*c.step for k in range(1,1501) if k*c.step*(D('9.37')+b*c.tick)<=cap]
  ok('grid_sell_'+str(b),v['admissible_volume']==max(grid) and v['next_risk']>cap and v['reserved_risk']<=cap,v['reserved_risk'])
  for n in [-10,0,25,36,50,100,2000]:
   a=reconcile(v,c,-1,cost,e-n*c.tick,v['admissible_volume'],sl,tp)
   ok('reserve_%d_fill_%d'%(b,n),a['protection']==(a['effective_risk']>cap) and (n>b or not a['protection']),a['effective_risk'])
 buy=solve(sp,1,e,tp,sl,cap,c,36,cost,free=1000,spread_ticks=36)
 ok('buy_ask',buy['adverse_entry']==e+D('.36') and buy['stop_price']==tp and buy['target_price']==sl)
 ok('minimum',size(limit=.97)['rejection_reason']=='risk' and size(limit=.973)['admissible_volume']==D('.1'))
 ok('free',size(free=1)['rejection_reason']=='margin' and size(free=20)['admissible_volume']==1)
 ok('commission_and_exit',size(fees=Costs(D('.04'),D('.1'),D('.1'),4,lambda v:v*v))['admissible_volume']<D('2.5'))
 ok('broker_no_undervalue',size()['reserved_risk']<=dec(load('readonly_status.json')['repriced']['reserved_risk']))
 for price,target,volume in [(sl+1,tp,2.5),(0,tp,2.5),(sl,tp+1,2.5),(sl,tp,2.6)]:
  ok('custody_'+str((price,target,volume)),reconcile(size(),c,-1,cost,e,volume,price,target)['protection'])
 hist=[dict(deal=i,date=i//5,known_ms=i,source='confirmed',ticks=i,cell='cell') for i in range(101)]
 ok('causal_cells',ticks('S6',36,hist,cut=99,cell='cell') is None and ticks('S6',36,hist,cut=100,cell='cell')==94 and ticks('S5',36,hist,cut=100,cell='other') is None)
 t=now();a=-102
 def proposal(i):
  return dict(id=str(i),account=a,side=-1,model='frozen_test',symbol=sp,cut=t+i,deadline=t+5000,source=t+1100,price=str(e),spread=36,sl=str(sl),tp=str(tp))
 g=dict(account=a,demo=True,server='Deriv-Demo',terminal_ok=True,magic_ok=True,fresh=True,emergency=False,suspended=False,foreign=False,source='Risk Guardian',complete=True,pending_unknown=False,model='frozen_test',accepted=t+500,now=t+1200,quote_ms=t+1100,price=str(e),spread=36,inventory=[],balance=9975.02,equity=9975.02,peak=10002.62,opening=10000,budget=str(cap),free=9975.02,volume_max=2.6,version=1,fee_ok=True,contract_ok=True,clock_ok=True,no_gaps=True,streak=1)
 with TemporaryDirectory(dir=W) as tmp:
  for name,adj,why in [('streak',dict(streak=4),''),('dd',dict(peak=10280),''),('dd_stop',dict(peak=10300),'risk'),('daily',dict(opening=10150,peak=10150),'risk'),('us',dict(inventory=[dict(symbol='US Tech 100',id='x',owned=True,protected=True,key='x',risk=24.5)]),'risk')]:
   j=Journal(Path(tmp)/name);j.begin(proposal(0));plan=j.reserve('0',dict(g,**adj),c,cost);j.close()
   ok(name,plan['rejection_reason']==why and plan['admissible_volume']<D('2.5'),plan['risk_budget'])
  path=Path(tmp)/'txn';j=Journal(path)
  j.begin(proposal(1));j.begin(proposal(2))
  for k,v,why in [('accepted',t+1001,'expired'),('quote_ms',t,'changed_quote'),('foreign',True,'identity_or_hold'),('emergency',True,'identity_or_hold'),('server','Real','identity_or_hold'),('demo',False,'identity_or_hold'),('account',-101,'identity_or_hold'),('pending_unknown',True,'guardian'),('clock_ok',False,'controls')]:
   rejects(lambda:j.reserve('1',dict(g,**{k:v}),c,cost),why);ok('deny_'+k,j.read('1')[0]=='RECEIVED')
  gate=Barrier(2)
  def worker(uid):
   r=Journal(path)
   try:
    gate.wait(3);return uid,r.reserve(uid,g,c,cost)
   finally:r.close()
  with ThreadPoolExecutor(2) as pool:results=dict(pool.map(worker,['1','2']))
  winners=[k for k,v in results.items() if not v['rejection_reason']]
  ok('concurrent_index_budget',len(winners)==1 and sum(v['reserved_risk'] for v in results.values())<=cap)
  u=winners[0]
  for k,v in [('price',7319),('version',2),('free',50),('now',t+5001),('budget','1')]:
   rejects(lambda:j.request_marker(u,dict(g,**{k:v})),'revalidate');ok('changed_'+k,j.read(u)[0]=='RISK_RESERVED')
  j.request_marker(u,g);j.close()
  j=Journal(path);rejects(lambda:j.request_marker(u,g),'duplicate');rejects(lambda:j.begin(dict(proposal(int(u)),id='repeat')),'UNIQUE')
  j.unknown(u);j.begin(proposal(3));rejects(lambda:j.reserve('3',g,c,cost),'ambiguous');rejects(lambda:j.reject(u,None),'no_final_proof')
  ok('restart_timeout_no_resend',j.read(u)[0]=='UNKNOWN_EXECUTION_STATE')
  ok('excess_only_not_reserve',not reconcile(size(),c,-1,cost,'7318.44',2.5,sl,tp)['protection'])
  fill=dict(account=a,id=u,position_ticket=100,deal_ticket=200,side=-1,symbol=sp,executed_price='7317.94',executed_volume='2.5',sl=str(sl),tp=str(tp))
  ans=j.fill(u,fill,c,cost);ok('adverse_latch',ans['protection'] and j.read(u)[0]=='PROTECTION_TRIGGERED',ans)
  j.close_marker(u);j.closed(u,100,201,a,2.5,'-2')
  rejects(lambda:j.reserve('3',g,c,cost),'local_hold')
  events=[json.loads(x[0]) for x in j.db.execute('select record from journal order by rowid')]
  ok('journal_ids',len(set(x['event_id'] for x in events))==len(events) and j.read(u)[0]=='RECONCILED')
  write('synthetic_journal.csv',events);j.close()
 write('risk_reservation_tests.csv',tests);print('OK risk',len(tests))
if __name__=='__main__':run()
