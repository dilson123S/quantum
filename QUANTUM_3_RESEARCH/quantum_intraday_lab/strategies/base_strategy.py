"""Cada candidato proviene de un prefijo cerrado. El censo ignora la duración realizada."""
from common import *
from strategies import q_impulse,q_reversion,q_expansion
from data.session_calendar import trading,session,period,schedule,permitted
from collections import defaultdict
import math,random,copy
import pandas as pd
ENG=dict(IMPULSE=q_impulse,REVERSION=q_reversion,EXPANSION=q_expansion)
def serial(z):return json.dumps(z,separators=(',',':'),allow_nan=False)
def eventid(s,k,a,t):return f'{s}|{k}|{a}|{t}'
def snapshot(b):
 return {v:getattr(b,v) for v in ('close','open','high','low','atr','mom3','mom6','mom12','body','clv','z','er','er15','slope15','slope60','close60','ema5060','compression','median_spread')}
def ready(b):
 return all(math.isfinite(v) for v in (b.atr,b.er15,b.slope15,b.ema5060,b.compression)) and b.atr>0
def make(s,k,a,b,z):
 t=int(b.close_time);opp=eventid(s,k,a,t)
 out=dict(opportunity_id=opp,instrument=s,strategy=k,arm=a,setup=t,period=period(t//DAY),day=t//DAY,
          initial=serial(z),state='SETUP_DETECTED',transitions=[['IDLE',t],['SETUP_DETECTED',t]])
 if a!='immediate':
  if k=='IMPULSE':out['transitions'].append(['WAIT_PULLBACK',t])
  out['transitions'].append(['WAIT_TRIGGER',t]);out['state']='WAIT_TRIGGER'
 return out
def finish(o,z,b,r,t):
 o.update(timestamp=t,session=session(t),final_setup=serial(z))
 if isinstance(r,str):o.update(state='CANCELLED',reason=r)
 else:
  s,sl,tp=r
  o.update(state='ENTRY_REQUESTED',side=s,stop_ref=sl,target_ref=tp,reason='',**snapshot(b))
  o['regime']='up' if b.close60>b.ema5060 else 'down' if b.close60<b.ema5060 else 'flat'
 o['transitions'].append([o['state'],t])
 return o
def stream(rows,k,a):
 engine=ENG[k];o=None;last=None
 for b in rows:
  t=int(b.close_time);d=t//DAY
  if o:
   if t-last.close_time!=5*M or d!=o['day'] or not ready(b):
    yield finish(o,z,last,'coverage',min(int(last.close_time)+5*M,o['day']*DAY+DAY-1))
    o=None
   else:
    n=(t-o['setup'])//(5*M);r=engine.trigger(z,b,last,n,a)
    if r is not None:
     yield finish(o,z,b,r,t)
     o=None
     if not (k=='EXPANSION' and r=='no_break'):last=b;continue
  last=b
  if o or not ready(b) or t%DAY==0 or period(d)=='warm' or not schedule(d)[0] or t>=schedule(d)[2]:continue
  z=engine.detect(b,a)
  if z is None:continue
  o=make(b.instrument,k,a,b,z)
  if a=='immediate':
   yield finish(o,z,b,engine.trigger(z,b,b,0,a),t);o=None
 if o:yield finish(o,z,last,'end_of_data',int(last.close_time))
def poolkey(b):
 return period(b.close_time//DAY),session(b.close_time),math.floor(math.log2(b.atr/b.close))
def placebos(rows,k,base):
 pool=defaultdict(list);s=rows[0].instrument
 rand=random.Random(f'{E["seed"]}:{s}:{k}')
 for b in rows:
  if ready(b) and period(b.close_time//DAY)!='warm' and permitted(b.close_time,S[k]['ttl']):
   pool[poolkey(b)].append(b)
 for a in pool.values():rand.shuffle(a)
 for orig in base:
  if orig['state']!='ENTRY_REQUESTED':continue
  r=copy.deepcopy(orig);r.update(side=-orig['side'],arm='opposite',paired=orig['opportunity_id'],opportunity_id=eventid(s,k,'opposite',orig['setup']))
  yield r
  key=orig['period'],orig['session'],math.floor(math.log2(orig['atr']/orig['close']))
  stack=pool[key];ix=next((i for i in range(len(stack)-1,-1,-1) if stack[i].close_time//DAY!=orig['day']),None)
  if ix is None:
   v=dict(orig,arm='random',paired=orig['opportunity_id'],opportunity_id=eventid(s,k,'random_missing',orig['setup']),state='CANCELLED',reason='unmatched')
   v['transitions']=orig['transitions'][:-1]+[['CANCELLED',orig['timestamp']]]
   yield v;continue
  b=stack.pop(ix);t=b.close_time;sd=orig['side']
  z=dict(direction=sd,vol_band=key[2])
  v=make(s,k,'random',b,z)
  v.update(paired=orig['opportunity_id'],unit_sl=sd*(orig['close']-orig['stop_ref'])/orig['atr'],unit_tp=sd*(orig['target_ref']-orig['close'])/orig['atr'])
  yield finish(v,z,b,(sd,0.,0.),t)
def generate(rows):
 for k,arms in ARMS.items():
  base=list(stream(rows,k,'base'))
  yield from base
  for a in arms:
   if a not in ('base','opposite','random'):yield from stream(rows,k,a)
  yield from placebos(rows,k,base)
def count(rows):
 from data.tick_reader import tape
 from simulation.execution_engine import admit
 cand=sorted((r for r in rows if r['state']=='ENTRY_REQUESTED'),key=lambda x:x['timestamp'])
 active=[];counts=[]
 for r in cand:
  adm=admit(r,tape(r['instrument'],r['day']))
  r['census']=adm['reason'] or 'eligible'
  if r['arm']=='base' and not adm['reason']:
   active=[a for a in active if a>r['timestamp']]
   r['overlap_ttl']=len(active)
   active.append(adm['expiry'])
  counts.append(dict(opportunity_id=r['opportunity_id'],**adm))
 return counts
def frequency(rows):
 from data.session_calendar import trading
 out=[];days=[]
 for sym in I:
  for k in ARMS:
   part=[r for r in rows if r['instrument']==sym and r['strategy']==k and r['arm']=='base']
   for p in ('A','B','S','AB'):
    a=[r for r in part if r['period'] in p]
    q=[r for r in a if r['state']=='ENTRY_REQUESTED']
    ok=[r for r in q if r['census']=='eligible']
    ds=[d for d in trading() if period(d) in p]
    if p!='AB':
     for d in ds:days.append(dict(instrument=sym,strategy=k,period=p,date=str(date(d)),eligible=sum(r['day']==d for r in ok),setups=sum(r['day']==d for r in a)))
    out.append(dict(instrument=sym,strategy=k,period=p,setups=len(a),triggered=len(q),cancelled=len(a)-len(q),days=len(ds),days_zero=len(ds)-len({r['day'] for r in ok}),potential=len(ok),per_day=len(ok)/len(ds),overlap_ttl=sum(r.get('overlap_ttl',0)>0 for r in ok),**{x:sum(r['census']==x for r in q) for x in ['geometry','cost','contract','rr','session','no_quote']},**{x:sum(r['session']==x for r in ok) for x in ['Asia','Europa','EEUU']}))
 pd.DataFrame(out).to_csv(OUT/'frequency.csv',index=False)
 pd.DataFrame(days).to_csv(OUT/'frequency_days.csv',index=False)
def census():
 from features.regime import panel,load_frames
 from validation.leakage_tests import validate
 import gzip
 rows=[];checks=[]
 require(len(pd.read_csv(OUT/'data_quality.csv'))==4*(END-START),'preparación')
 with gzip.open(CACHE/'context.csv.gz','wt',encoding='utf8',newline='') as f:
  for i,s in enumerate(I):
   room();frames=load_frames(s);x=panel(frames)
   x[['instrument','close_time','open','high','low','close']].to_csv(f,index=False,header=i==0)
   series=list(x.itertuples(index=False))
   sample=list(generate(series))
   require(len({v['opportunity_id'] for v in sample})==len(sample),'duplicada')
   checks.append(validate(s,frames,series,sample))
   rows.extend(sample)
   print(s,len(sample),'verificado',checks[-1],flush=True)
 write(OUT/'causality.json',checks)
 allfills=count(rows)
 for r in rows:r['transitions']=serial(r['transitions'])
 pd.DataFrame(rows).to_csv(OUT/'opportunities.csv',index=False)
 pd.DataFrame([r for r in rows if r['state']=='ENTRY_REQUESTED']).to_csv(OUT/'signals.csv',index=False)
 pd.DataFrame(allfills).to_csv(OUT/'census_checks.csv',index=False)
 frequency(rows)
 files=['frequency.csv','frequency_days.csv','opportunities.csv','signals.csv','census_checks.csv','data_quality.csv','causality.json','contracts.csv']
 write(OUT/'census_lock.json',dict(utc=utc(),plan=hashfile(ROOT/'preregistro.json'),files={f:hashfile(OUT/f) for f in files}))
 print(len(rows),len(allfills),'censo sellado',utc())
