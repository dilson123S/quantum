"""Fechas externas. Sólo en proceso aislado. V0 con calendario y costes del escenario."""
from run import *
from transfer import contract, SELECT
from data.bar_builder import bars
from data.session_calendar import schedule,HOL
from simulation.cost_engine import quote
from strategies.base_strategy import make
import types,math
sys.path.insert(0,str(W/'.libs'))
import duckdb
HOLIDAYS='2023-01-02 2023-01-16 2023-02-20 2023-04-07 2023-05-29 2023-06-19 2023-07-04 2023-09-04 2023-11-23 2023-12-25 2024-01-01 2024-01-15 2024-02-19 2024-03-29 2024-05-27 2024-06-19 2024-07-04 2024-09-02 2024-11-28 2024-12-25'.split()
def clone(f,**changes):
 return types.FunctionType(f.__code__,dict(f.__globals__,**changes),f.__name__,f.__defaults__,f.__closure__)
def ext_admission(r,q,stress=False,fixed=None):
 s=r['instrument'];side=r['side'];t=r['timestamp'];times,b,a=q
 rate=45 if s=='XAGUSD' else 30
 lag=3000 if stress else 1000
 j=times.searchsorted(t+lag)
 px=0
 if j<len(times):
  bid,ask=quote(int(b[j]),int(a[j]),stress)
  px=ask+int(stress) if side>0 else bid-int(stress)
 fee=2*px*rate/1e6*(1.5 if stress else 1)
 original=clone(admit,costs=lambda sym,st:(lag,int(stress),fee))
 return original(r,q,stress,fixed)
def windows(s,yr,hashes):
 con=duckdb.connect(':memory:',config={'threads':'1','memory_limit':'850MB','preserve_insertion_order':'true'})
 con.execute("set timezone='UTC'")
 for year,month in [(yr-1,m) for m in range(10,13)]+[(yr,m) for m in range(1,13)]:
  file=W/'externo'/f'{s}_{year}-{month:02d}.parquet'
  assert sha(file)==hashes[file.name],file
  arr=con.execute('select epoch_ms(timestamp) t, bid::bigint b,ask::bigint a from read_parquet(?)',[str(file)]).fetchnumpy()
  t,b,a=map(np.asarray,(arr['t'],arr['b'],arr['a']))
  assert len(t)>0 and (np.diff(t)>=0).all() and (b>0).all() and (a>=b).all(),file
  first=day(f'{year}-{month:02d}-01')
  last=day(f'{year+int(month==12)}-{month%12+1:02d}-01')
  assert first*DAY<=t[0]<=t[-1]<last*DAY
  for d in range(first,last):
   j,k=t.searchsorted([d*DAY,(d+1)*DAY])
   yield d,(t[j:k],b[j:k],a[j:k])
 con.close()
def analyse(s,yr,hashes,coverage):
 first=day(f'{yr}-01-01');end=day(f'{yr+1}-01-01')
 def phase(d):return str(yr) if first<=d<end else 'warm'
 engine=clone(stream,make=clone(make,period=phase),period=phase)
 position=clone(run_rows,admit=ext_admission)
 collect={tf:[] for tf in (5,15,60)}
 for d,q in windows(s,yr,hashes):
  t,b,a=q;ok,_,cut,_=schedule(d);eligible=bool(ok and d>=first)
  tt=t[t<cut]
  gaps=np.diff(np.r_[d*DAY,tt,cut])
  row=dict(symbol=s,year=yr,day=str(date(d)),eligible=eligible,ticks=len(t),ticks_window=len(tt),gap_max_s=gaps.max()/1000,gaps_60=int((gaps>M).sum()),same_ms=int((np.diff(t)==0).sum()),median_spread=np.median(a-b) if len(t) else None)
  for tf in collect:
   f=bars(s,q,tf)
   if len(f):collect[tf].append(f)
   row['complete_'+str(tf)]=int(f.complete.sum()) if len(f) else 0
  coverage.append(row)
 panel_s=panel({tf:pd.concat(v,ignore_index=True) for tf,v in collect.items()})
 events=list(engine(panel_s.itertuples(index=False),'IMPULSE','base'))
 sig=[v for v in events if v['state']=='ENTRY_REQUESTED']
 # Mantener en memoria sólo los días con solicitud.
 days={v['day'] for v in sig}
 prices={d:tuple(u.copy() for u in q) for d,q in windows(s,yr,hashes) if d in days}
 for v in sig:
  v['census']=ext_admission(v,prices[v['day']])['reason'] or 'eligible';v['paired']=None
 trades,reject,_,_=position(sig,get=lambda name,d:prices[d])
 for v in trades:
  if not v['complete']:continue
  # Reconciliar el cargo al cerrar, con el nocional efectivamente negociado en cada lado.
  old=v['fee'];new=(v['entry']+v['exit_price'])*(45 if s=='XAGUSD' else 30)/1e6*(1 if v['scenario']=='base' else 1.5)
  v['admission_fee']=old;v['fee']=new;v['fee_r']=new/v['denominator']
  v['net_ticks']=v['side']*(v['exit_price']-v['entry'])-new
  v['net_r']=v['net_ticks']/v['denominator']
  u=I[s]['min']*I[s]['contract']*I[s]['tick']
  v['net_min_usd']=u*v['net_ticks'];v['risk_min_usd']=u*v['denominator']
  assert abs(v['net_r']-(v['gross_r']-v['spread_r']-v['limit_r']-v['slippage_r']-v['fee_r']))<1e-9
  for key in ['min_mark_r','max_mark_r','within_dd_r']:v.pop(key,None)
 print(s,yr,len(events),len(sig),len(trades),len(reject),flush=True)
 return events,trades,reject
def agg(yr,e,tx,r,cov):
 rows=[]
 for s in SELECT:
  g=cov[(cov.symbol==s)&cov.eligible];n0=len(g);missing=sum(g.ticks_window==0)
  assert n0 in (250,251,252,253)
  for sc in ('base','fixed','full'):
   t=tx[(tx.instrument==s)&(tx.scenario==sc)]
   rej=r[(r.instrument==s)&(r.scenario==sc)]
   a=e[(e.instrument==s)&(e.state=='ENTRY_REQUESTED')]
   if sc!='fixed':assert len(a)==len(t)+len(rej)
   for dim,keys in {'all':['all'],'quarter':[1,2,3,4],'side':[1,-1],'session':['Asia','Europa','EEUU']}.items():
    for key in keys:
     def pick(f):
      if dim=='all':return f
      if dim=='quarter':return f[pd.to_datetime(f.timestamp,unit='ms').dt.quarter==key]
      return f[f[dim]==key]
     part=pick(t);x=part[part.complete].sort_values('exit_time')
     n=len(x);z=x.net_r
     vals=np.r_[0.,z.cumsum()]
     days=n0 if dim!='quarter' else int((pd.to_datetime(g.day).dt.quarter==key).sum())
     rec=dict(year=yr,symbol=s,scenario=sc,group=dim,bucket=key,days=days,year_missing_sessions=missing,requests=len(pick(a)),rejected=len(pick(rej)),positions=len(part),incomplete=len(part)-n,trades=n,freq=n/days,wins=(z>0).sum(),losses=(z<0).sum())
     if n:
      rec.update(net_r=z.sum(),gross_r=x.gross_r.sum(),spread_r=x.spread_r.sum(),commission_r=x.fee_r.sum(),cost_r=x.gross_r.sum()-z.sum(),avg_r=z.mean(),closed_dd=max(np.maximum.accumulate(vals)-vals),pf=z[z>0].sum()/-z[z<0].sum() if (z<0).any() else None,without_best=z.sum()-max(z.max(),0),best_share=z.max()/z[z>0].sum() if (z>0).any() else None,net_min_usd=x.net_min_usd.sum())
     rows.append(rec)
 return rows
def work(yr):
 suffix='23' if yr==2023 else ''
 h=read(O/('external_lock'+suffix+'.json'))
 assert sha(W/('ampliacion.md' if suffix else 'externo.md'))==h['hash']
 hashes={v['name']:v['sha'] for v in read(O/('ext_files'+suffix+'.json'))}
 assert len(hashes)==45
 HOL.update(HOLIDAYS);schedule.cache_clear()
 e=[];tx=[];r=[];cov=[]
 for s in SELECT:
  I[s]=contract(s)
  try:
   a,b,c=analyse(s,yr,hashes,cov);e.extend(a);tx.extend(b);r.extend(c)
  finally:del I[s]
 for name,records in [('origins',e),('trades',tx),('rejections',r),('coverage',cov)]:csv(records,'external_'+name+str(yr))
 summary=agg(yr,*map(pd.DataFrame,[e,tx,r,cov]))
 csv(summary,'external_summary'+str(yr))
def run():work(int(sys.argv[2]))
