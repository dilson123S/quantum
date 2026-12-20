import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
from execution_risk_engine import *
from execution_risk_engine.risk_reservation import event
from execution_risk_engine.fill_reconciliation import reconcile
from types import SimpleNamespace as Obj
from decimal import ROUND_FLOOR
import ast,math,datetime as dt
terms=load(B/'Quantum_Experimental/contracts.json')['terms']
dest=B/'Quantum_Experimental/competicion'
sp='US SP 500';c=Contract.from_spec(sp,terms[sp]);cost=Costs(D('0.02'))
def original(snap,vol):
 # Replay exactly the original pure functions, never import their sending modules.
 plan=snap['plan'];q=plan['quote'];s=plan['decision'];key=s['model']
 env=dict(TERMS=terms,FROZEN=key,ROOT=B/'Quantum_Experimental',json=json,hashlib=hashlib,D=D,ROUND_FLOOR=ROUND_FLOOR,math=math,MAGIC=30902901,PROFILE=plan['profile'])
 for file in [dest/'admision.py',dest/'enlace/custodia.py']:
  tree=ast.parse(file.read_bytes())
  parts=[x for x in ast.walk(tree) if isinstance(x,ast.FunctionDef) and x.name in ('test_plan','check','pos','same','token','reconcile_all')]
  exec(compile(ast.Module(parts,type_ignores=[]),str(file),'exec'),env)
 pin=dict(mode='review',book='HybridV1',policy='Flexible',server='Deriv-Demo',login=-102,primary_login=-101,terminal='experimental',data_dir='experimental',primary_terminal='primary',primary_data_dir='primary',cut=0,group='archived')
 a=dict(pin,emergency_ok=True,paused=False,currency='USD',hedging=True,authenticated=True,single_coordinator=True,inventory_ok=True,pending=0,orders=0,unknown=False,foreign=False,peak=10002.62,opening=10000,equity=9975.02,balance=9975.02,active=[],spec=terms[sp],group_verified=True,fee_verified=True,margin_verified=True,cost_per_lot=.02,financing=0,source_current=True,bracket_intact=True,clock_ok=True,no_gaps=True,boot=0,day_stop=False,dd_stop=False,streak=1,margin_lot=7318.94/400,stop_lot=9.37,free=9975.02)
 a['mode']='demo'
 s=dict(s,**{k:plan[k] for k in ('reference','sl','tp')})
 replay=env['test_plan'](pin,a,s,q,price_shift=plan['price_shift'])
 assert D(replay['reference_lots'])==D('2.6') and D(replay['risk'])==D('24.362')
 ticket=700019;uid=plan['id'];locked=[]
 ledger=Obj(pending=lambda:[dict(id=uid,ticket=ticket,status='OPEN',terms=json.dumps(dict(plan,reference_lots=str(vol))))],lock=locked.append)
 p=Obj(magic=30902901,identifier=ticket,ticket=ticket,symbol=sp,type=1,price_open=7318.69,sl=7328.29,tp=7304.99,volume=vol,profit=0,swap=0)
 e=Obj(magic=30902901,position_id=ticket,symbol=sp,type=1,entry=0,price=7318.69,volume=vol,fee=0,swap=0,commission=0,comment=env['token'](uid))
 active,due=env['reconcile_all'](ledger,[p],[e],1797612901868)
 assert (locked==['fill_or_protection'])==(vol==2.6)
 assert bool(due)==(vol==2.6)
 return dict(volume=vol,locked=locked,due=[x[1] for x in due])
def incident():
 db=ro('demo.sqlite')
 t=700019
 plan=json.loads(db.execute('select terms from reviews where ticket=?',(t,)).fetchone()[0])
 x=load(B/'quantum_rust_runtime/evidence/post_cut_D002.json')
 assert plan['id']==x['id']
 deals=json.loads(db.execute('select info from deals where ticket=?',(t,)).fetchone()[0])
 assert deals==x['deals'] and round(sum(d['profit']+d['fee']+d['swap']+d['commission'] for d in deals),2)==-1.59
 p=dict(id=x['id'],account='D002',symbol=sp,model=plan['decision']['model'])
 prices=tuple(dec(x)/100 for x in (plan['executed_quote'],plan['sl'],plan['tp']))
 cap=dec(plan['cap']);spread=plan['quote']['ask']-plan['quote']['bid']
 assert prices==(D('7318.94'),D('7328.29'),D('7304.99')) and spread==36
 logs=[];res=[]
 for r in db.execute('select * from reviews where ticket is not null order by ticket'):
  e=json.loads(r['terms']);j=json.loads(db.execute('select info from deals where ticket=?',(r['ticket'],)).fetchone()[0])[0]
  known=db.execute("select ms from log where id=? and kind='confirmed_entry'",(r['id'],)).fetchone()[0]
  age=e['quote']['now']-e['quote']['source'];ts=dt.datetime.fromtimestamp(j['ms']/1000,dt.timezone.utc)
  cell=(e['symbol'],e['side'],ts.hour//4,'FOK',int(e['decision']['atr']//500),age//250)
  prior=[v for v in logs if v['known_ms']<e['origin'] and v['cell']==cell]
  logs.append(dict(source='confirmed',date=str(ts.date()),ticket=r['ticket'],deal=j['deal'],cell=cell,symbol=e['symbol'],direction=e['side'],session_utc4h=ts.hour//4,execution='FOK',atr_ticks=e['decision']['atr'],age_ms=age,known_ms=known,cut=e['origin'],ticks=(dec(j['price'])*100-e['executed_quote'])*e['side'],previous=len(prior)))
 write('slippage_analysis.csv',logs)
 for i in range(8):
  s='S'+str(i);b=ticks(s,spread,logs,cut=plan['origin'],cell=logs[-1]['cell'])
  if b is None:res.append(dict(policy=s,admission_status='INSUFFICIENT_HISTORY'));continue
  z=solve(sp,-1,*prices,cap,c,b,cost,free=9975.02,spread_ticks=spread)
  a=reconcile(z,c,-1,cost,deals[0]['price'],z['admissible_volume'],prices[1],prices[2])
  res.append(dict(policy=s,reserve_ticks=b,**z,**a))
 before=res[0];after=res[4]
 assert [before[k] for k in ('estimated_loss','effective_risk','excess')]==list(map(D,['24.362','25.012','0.07445']))
 # Decimal contract before rounding vs the terminal's cents. Require agreement on the lot and cap.
 actual=load('readonly_status.json')['repriced']
 assert after['effective_risk']==D('24.05') and after['reserved_risk']==(D('7328.29')-D('7318.58')+cost.commission)*D('2.5') and not after['protection']
 assert dec(actual['admissible_volume'])==after['admissible_volume'] and dec(actual['next_risk'])>cap>=dec(actual['reserved_risk'])>=after['reserved_risk']
 after['mt5']=actual
 minimum=next(n for n in range(37) if (D('9.37')+n*c.tick)*D('2.6')>cap)
 assert minimum==23 and all(r['protection'] for r in res[:4])
 write('volume_solver_results.csv',res)
 times={r['kind']:r['ms'] for r in db.execute('select * from log where ms between 1797612900000 and 1797612904000')}
 close=db.execute('select ms from liquidar where ticket=?',(t,)).fetchone()[0]
 prev='';info={}
 for state,ms,why in [('PROPOSED',plan['decision']['sealed'],'V1'),('RECEIVED',plan['decision']['seen'],'neural'),('VALIDATED',plan['checked_ms'],'prepare'),('RISK_RESERVED',None,'legacy UNKNOWN, exact timestamp unavailable'),('REQUEST_SENT',x['send'],'single request'),('FILL_CONFIRMED',deals[0]['ms'],'entry deal'),('PROTECTION_TRIGGERED',None,'fill_or_protection inferred before closing request'),('CLOSE_REQUESTED',close,'protection'),('CLOSE_CONFIRMED',deals[1]['ms'],'exit deal'),('RECONCILED',None,'CLOSED, reconciliation timestamp not archived')]:
  if state=='VALIDATED':info.update(requested_price=prices[0],requested_volume='2.60',risk_budget=cap,reserved_risk=before['estimated_loss'])
  if state=='FILL_CONFIRMED':info.update(executed_price=deals[0]['price'],executed_volume='2.60',effective_risk=before['effective_risk'],position_ticket=t,deal_ticket=deals[0]['deal'])
  if state=='CLOSE_CONFIRMED':info.update(deal_ticket=deals[1]['deal'],close_price=deals[1]['price'],net=-1.59)
  logs_event=event(p,prev,state,why,ms,None,**info,source='historical_reconstruction')
  if not prev:journal=[]
  journal.append(logs_event);prev=state
 write('execution_event_journal.csv',journal)
 dump('incident_reproduction.json',dict(ticket=t,deal_ledger=deals,hold='fill_or_protection',old_classification=x['decision_status'],corrected_reporting='EXECUTED_PROTECTION_CLOSED',entry_function='servicio.prepare -> conciliar.review -> admision.test_plan',guard='custodia.Custodia.reconcile_all',cost_reserve='.052',old=before,selected=after,min_ticks_change_volume=minimum,replay=[original(dict(plan=plan),v) for v in (2.6,2.5)],known_prior=logs[-1]['previous'],clock='wall only, null when unavailable'))
 print('OK replay',before['excess'],after['admissible_volume'],after['effective_risk'],minimum)
if __name__=='__main__':incident()
