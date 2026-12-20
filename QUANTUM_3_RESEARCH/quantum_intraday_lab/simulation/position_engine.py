"""Resolución cronológica de operaciones en ticks. No hay transporte."""
from common import *
from data.tick_reader import tape
from simulation.execution_engine import admit,quote
from data.contract_adapter import monetary
from collections import defaultdict
import numpy as np,pandas as pd
def close(r,f,q,stress=False,ref=None):
 s=r['side'];start=f['idx'];t,b,a=q;limit=f['expiry'];entry=f['entry'];sl=f['stop_loss'];tp=f['take_profit']
 end=min(len(t),int(t.searchsorted(limit))+1)
 u=t[start:end];v,w=quote(b[start:end],a[start:end],stress)
 y=v if s>0 else w
 hit_sl=s*(y-sl)<=0;hit_tp=s*(y-tp)>=0
 hit=np.flatnonzero(hit_sl|hit_tp|(u>=limit))
 fail=np.flatnonzero(np.diff(u)>M)+1
 if not len(hit) or (len(fail) and fail[0]<=hit[0]):
  return dict(exit_reason='DATA_FAILURE',exit_time=limit,complete=False)
 j=int(hit[0]);last=int(y[j]);ts=int(u[j])
 reason='STOP_LOSS' if hit_sl[j] else 'TAKE_PROFIT' if hit_tp[j] else 'TIME_EXIT'
 px=(tp if hit_tp[j] else last)-s*f['slip']
 denom=f['stop_distance'] if ref is None else ref['stop_distance']
 gross=s*(int(v[j]+w[j])-f['ask']-f['bid'])/2
 cross=(f['ask']-f['bid']+int(w[j]-v[j]))/2
 cap=s*(last-tp) if hit_tp[j] else 0
 net=s*(px-entry)-f['fee']
 require(abs(gross-cross-cap-2*f['slip']-f['fee']-net)<1e-7 and cap>=0,'contabilidad')
 gross_path=s*(y[:j+1]-entry)
 path=(gross_path-f['fee']-f['slip'])/denom
 path[-1]=net/denom
 dd=float((np.maximum.accumulate(np.maximum(path,0))-path).max())
 scale=monetary(r['instrument'],1.,I[r['instrument']]['min'])
 return dict(exit_time=ts,exit_price=px,exit_reason=reason,exit_bid=int(v[j]),exit_ask=int(w[j]),complete=True,duration_min=(ts-f['entry_time'])/M,
   denominator=denom,net_r=net/denom,gross_r=gross/denom,spread_r=cross/denom,slippage_r=2*f['slip']/denom,limit_r=cap/denom,fee_r=f['fee']/denom,
   gap_sl_r=max(0,s*(sl-last))/denom if hit_sl[j] else 0.,net_ticks=net,net_min_usd=scale*net,risk_min_usd=scale*denom,
   max_mark_r=max(float(path.max()),0.),min_mark_r=min(float(path.min()),0.),within_dd_r=dd,mfe_r=max(int(gross_path.max()),0)/denom,mae_r=max(-int(gross_path.min()),0)/denom)
def run_rows(rows,get=tape):
 trades=[];reject=[];busy=defaultdict(int);paths=[];stress=[]
 for r in rows:
  k=(r['instrument'],r['strategy'],r['arm']);key=r['opportunity_id']
  q=get(k[0],r['day']);base=None
  head={x:r[x] for x in ['opportunity_id','instrument','strategy','arm','setup','timestamp','day','period','session','side','atr','paired']}
  def settle(mode,prior=None):
   x=dict(head,scenario=mode)
   bkey=(k,mode)
   def refused(reason):
    x['reason']=reason;x['status']='REJECTED'
    reject.append(x)
    paths.append(dict(scenario=mode,opportunity_id=key,transition='REJECTED',at=x.get('entry_time',r['timestamp']),detail=reason))
   if prior is None and busy[bkey]>r['setup']:
    refused('occupied');return
   f=admit(r,q,mode!='base',prior)
   if mode=='base':require((f['reason'] or 'eligible')==r['census'],'deriva censo')
   x.update(f)
   if f['reason']:refused(f['reason']);return
   paths.append(dict(scenario=mode,opportunity_id=key,transition='POSITION_OPEN',at=f['entry_time'],detail=''))
   z=close(r,f,q,mode!='base',prior)
   x.update(z);x['status']='CLOSED' if z['complete'] else 'DATA_FAILURE'
   if prior is None:busy[bkey]=z['exit_time']
   paths.append(dict(scenario=mode,opportunity_id=key,transition=z['exit_reason'],at=z['exit_time'],detail=''))
   if z['complete']:paths.append(dict(scenario=mode,opportunity_id=key,transition='CLOSED',at=z['exit_time'],detail=''))
   trades.append(x)
   return x
  base=settle('base')
  full=settle('full')
  fixed=settle('fixed',base) if base and base['complete'] else None
  def net(x):return x['net_r'] if x and x['complete'] else None
  if r['arm']=='base' or base:
   y=dict(head,base_r=net(base),full_r=net(full),fixed_r=net(fixed))
   for label,pos in [('base',base),('fixed',fixed),('full',full)]:
    if pos:
     for z in ['entry_time','entry','stop_loss','take_profit','stop_distance','denominator','bid','ask','exit_reason','exit_time','spread_r','fee_r','slippage_r','limit_r','gross_r']:
      y[label+'_'+z]=pos.get(z)
   stress.append(y)
 return trades,reject,paths,stress
def experiment():
 from validation.census_audit import verify
 verify();room()
 files=sorted(f for p in ('simulation','strategies','data','features') for f in (ROOT/p).glob('*.py'))
 write(OUT/'sim_lock.json',dict(utc=utc(),preregistration=hashfile(ROOT/'preregistro.json'),hashes={f.relative_to(ROOT).as_posix():hashfile(f) for f in files}))
 df=pd.read_csv(OUT/'signals.csv',float_precision='round_trip',keep_default_na=False,na_values={'unit_sl':[''],'unit_tp':['']})
 for col in ['unit_sl','unit_tp']:
  require(pd.api.types.is_float_dtype(df[col]) and df.loc[df.arm=='random',col].notna().all(),'control no numérico '+col)
 df.side=df.side.astype(float).astype(int)
 df=df.sort_values(['day','instrument','timestamp','setup','opportunity_id'])
 trades=[];reject=[];paths=[];stress=[]
 for sym in I:
  room()
  rows=df[df.instrument==sym].to_dict('records')
  t,r,p,h=run_rows(rows)
  trades+=t;reject+=r;paths+=p;stress+=h
  print('Resolución terminada',sym,len(rows),utc(),flush=True)
 t=pd.DataFrame(trades)
 require(not t.duplicated(['scenario','opportunity_id']).any(),'id')
 for key,g in t[t.scenario!='fixed'].groupby(['scenario','instrument','strategy','arm']):
  g=g.sort_values('entry_time')
  require((g.exit_time.iloc[:-1].values<=g.entry_time.iloc[1:].values).all(),('solape',key))
 a=pd.DataFrame(reject)
 require(len(t[t.scenario!='fixed'])+len(a[a.scenario!='fixed'])==2*len(df),'faltantes')
 for f,v in [('trades',t),('rejected_trades',a),('transitions',pd.DataFrame(paths)),('stress_pairs',pd.DataFrame(stress))]:v.to_csv(OUT/(f+'.csv'),index=False)
 print('Cierres e incidencias',len(t),'rechazos',len(a),flush=True)
