"""Segundo cálculo independiente de activaciones y de cada flujo de caja desde las cotizaciones.
No llama a detect, trigger, stream, admit, close ni al simulador de cartera.
"""
from base import *
from data.bar_builder import barfile
from common import START,END
import math
from dataclasses import dataclass

def minute_record(s,q,tf):
 t,b,a=q
 if not len(t):return []
 mid=(a+b)*.5
 step=tf*M
 starts=np.unique(t//step*step)
 offsets=np.searchsorted(t,starts);res=[]
 for t0,j,k in zip(starts,offsets,np.r_[offsets[1:],len(t)]):
  if t[j]-t0>M or t0+step-t[k-1]>M or (k>j+1 and np.diff(t[j:k]).max()>M):continue
  res.append((int(t0+step),mid[j],mid[k-1],mid[j:k].max(),mid[j:k].min()))
 return res
def bars_map(s,tf):
 raw=pd.read_csv(barfile(s,tf),float_precision='round_trip')
 return {r.close_time:(r.open,r.close,r.high,r.low) for r in raw[raw.complete].itertuples()}
def verify_events(s,v,rows,quotes,prior,htf):
 n=0;step={'V1':5,'V2':1,'V3':3}[v]*M
 for r in rows.itertuples():
  z=json.loads(r.initial);d=z['direction'];w=z['hi']-z['lo']
  seen=False;entry=None
  for ts in range(r.setup+step,r.setup+step*(31 if v=='V2' else 7),step):
   if any(ts//(tf*M)*(tf*M) not in u for tf,u in htf.items()) or ts not in quotes or ts//DAY!=r.day or ts//(5*M)*(5*M) not in prior and v!='V3':
    reason='coverage';break
   sample=[quotes[j] for j in range(r.setup+step,ts+1,step)]
   op,c,hi,lo=sample[-1]
   edge=min(q[3] for q in sample) if d>0 else max(q[2] for q in sample)
   frac=(z['hi']-edge)/w if d>0 else (edge-z['lo'])/w
   if v=='V1' and frac>=.25:reason='reaches_25';break
   if frac>.60:reason='origin_broken' if frac>1 and v=='V3' else 'too_deep';break
   clv=(c-lo)/(hi-lo) if hi>lo else .5
   if seen and d*(c-op)>0 and (clv if d>0 else 1-clv)>=.65:
    hist=[quotes.get(j) for j in range(ts-(3 if v=='V2' else 1)*step,ts,step)]
    if None in hist:reason='coverage';break
    if (d>0 and c>max(q[2] for q in hist) or d<0 and c<min(q[3] for q in hist)) and d*(c-hist[0][1])>0:
     entry=ts;reason='ok';break
   seen=seen or frac>=(.10 if v=='V1' else .25)
  else:reason='expired'
  actual='ok' if r.state=='ENTRY_REQUESTED' else r.reason
  check(actual==reason and ts==r.timestamp,(r.opportunity_id,ts,reason,actual,r.timestamp))
  if entry:
   check(abs(r.stop_ref-(edge-.15*d*r.atr))<1.e-8,'stop')
   if v=='V2':
    causal=entry//(5*M)*(5*M)
    check(causal==r.atr_at and abs(prior[causal]-r.atr)<1e-10,r.opportunity_id)
  n+=1
 return n
def check_tape(q,row):
 t,b,a=q;heavy=row.scenario!='base';s=row.side;delay=3000 if heavy else 1000
 i=t.searchsorted(row.timestamp+delay)
 check(i==row.idx and t[i]==row.entry_time and t[i]<=row.timestamp+5000,row.opportunity_id)
 k=t.searchsorted(row.expiry,side='left')+1
 bid=b[i:k].copy();ask=a[i:k].copy()
 if heavy:
  dist=np.ceil((ask-bid)/4).astype('i8');bid-=dist;ask+=dist
 slip=int(heavy);fee=2+slip
 entry=ask[0]+slip if s>0 else bid[0]-slip
 check(entry==row.entry and row.fee==fee and row.stop_distance==s*(entry-row.stop_loss),'fill')
 if not heavy:
  check(.6<=row.stop_distance/row.atr<=2 and (ask[0]-bid[0]+2)/row.stop_distance<=.1,'admisión')
  check(row.expiry==row.entry_time+(54 if row.version=='V3' else 90)*M,'reloj')
  check(row.take_profit==math.floor(.5+entry+1.5*s*row.stop_distance),'objetivo')
 side=bid if s>0 else ask
 def first(c):
  ix=c.nonzero()[0]
  return ix[0] if ix.size else np.inf
 j,reason=min((first((side-row.stop_loss)*s<=0),'STOP_LOSS'),(first((side-row.take_profit)*s>=0),'TAKE_PROFIT'),(first(t[i:k]>=row.expiry),'TIME_EXIT'))
 check(j<np.inf and t[i+j]==row.exit_time and reason==row.exit_reason and np.diff(t[i:i+j+1]).max(initial=0)<=M,'salida')
 final=(row.take_profit if reason=='TAKE_PROFIT' else side[j])-s*slip
 pnl=s*(final-entry)-fee
 check(pnl==row.net_ticks and abs(pnl/row.denominator-row.net_r)<1e-12,'neto')
def run():
 verify_old(True);f=frame('impulse_funnel');paths=frame('rejected_path_analysis')
 check(len(f)==f.opportunity_id.nunique()==1487 and len(paths)==1487*3 and not paths.duplicated(['opportunity_id','minutes']).any(),'embudo')
 check((paths.covered==paths.net_ticks.notna()).all(),'censura')
 t=frame('variant_trades');o=frame('variant_signals')
 check(t.complete.all() and not t.duplicated(['opportunity_id','scenario']).any(),'trayectorias')
 check((t.gross_r-t.limit_r-t.spread_r-t.slippage_r-t.fee_r-t.net_r).abs().max()<1e-10,'descomposición')
 nrows=0;report=[]
 for s in TARGET:
  print(s,now(),flush=True)
  signals=o[(o.arm=='base')&(o.instrument==s)]
  f5=pd.read_csv(C/(s+'.csv.gz'),float_precision='round_trip').set_index('close_time').atr.to_dict()
  htf={k:set(v.loc[v.complete,'close_time']) for k,v in load_frames(s).items() if k in (15,60)}
  f3={};records={d:x for d,x in t[t.instrument==s].groupby('day')}
  for d in range(START,END):
   q=tape(s,d)
   f3.update({ts:tuple(z) for ts,*z in minute_record(s,q,3)})
   if d in records:
    for row in records[d].itertuples():check_tape(q,row);nrows+=1
  atr=0;prev=None;atr3={}
  for j,(ts,(_,c,hi,lo)) in enumerate(f3.items()):
   span=hi-lo if not j else max(hi,prev)-min(lo,prev)
   atr=atr+span/14 if j<14 else (13*atr+span)/14
   atr3[ts]=atr;prev=c
  for x in signals.query("version=='V3'").itertuples():
   z=json.loads(x.initial);w=[f3[x.setup-i*3*M] for i in range(3)]
   check(max(v[2] for v in w)==z['hi'] and min(v[3] for v in w)==z['lo'],'rango M3')
   if x.state=='ENTRY_REQUESTED':check(abs(atr3[x.timestamp]-x.atr)<1e-8,'ATR14 M3')
  for v in CFG['variants']:
   count=verify_events(s,v,signals[signals.version==v],f3 if v=='V3' else bars_map(s,5 if v=='V1' else 1),f5,htf)
   report.append(dict(symbol=s,version=v,checked=count))
 ledger=frame('portfolio_ledger')
 for (p,k),x in ledger[ledger.accepted].groupby(['stage','book']):
  y=x.sort_values('exit_time');net=y.volume*y.net_ticks*.01
  curve=np.r_[0,net.cumsum()];dd=(np.maximum.accumulate(curve)-curve).max()
  a=frame('portfolio_diagnostic');u=a[(a.stage==p)&(a.book==k)].iloc[0]
  check(abs(net.sum()-u.net_usd)<1e-7 and abs(dd-u.realized_dd_usd)<1e-7 and len(y)==u.n,'cartera')
  for r in y.itertuples():
   check(r.aggregate_fraction<=.005000001 and r.risk_usd<=.0025*r.mark_capital+1e-7,'tope')
   check(((y.instrument==r.instrument)&(y.entry_time<r.exit_time)&(y.exit_time>r.entry_time)).sum()<=1,'solape')
 pairs=frame('paired_comparison');u=frame('incremental_frequency')
 for r in u.itertuples():
  y=pairs[(pairs.instrument==r.instrument)&(pairs.version==r.version)&pairs.period.isin(list(r.period))]
  check(abs(y.var_ret.sum()-y.ref_ret.sum()-r.delta_r)<1e-9 and abs(r.delta_r-r.new_net_r+r.foregone_net_r-r.paired_delta_r)<1e-9,'pares')
 check(nrows==len(t),'cobertura')
 check(len(frame('statistical_results'))==148,'registro acumulado')
 result=dict(utc=now(),secondary_calculation=True,matches=report,settled=nrows,books=10,errors=0)
 dump(R/'independent.json',result);print(result)
