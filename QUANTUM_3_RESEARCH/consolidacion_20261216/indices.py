from cross import *
from functools import lru_cache
from collections import defaultdict
IDX={'US Tech 100':'ustech','US SP 500':'us500'}
def request(fee_model,s,r,q,stress=False,fixed=None):
 side=r['side'];t=r['timestamp'];times,b,a=q
 lag=3000 if stress else 1000;slip=10 if stress else 0
 j=times.searchsorted(t+lag)
 px=0
 if j<len(times):
  bid,ask=quote(int(b[j]),int(a[j]),stress)
  px=ask+slip if side>0 else bid-slip
 fee=(2*px*45/1e6 if fee_model=='external' else 20)*(1.5 if stress else 1)
 return clone(admit,costs=lambda sym,st:(lag,slip,fee))(r,q,stress,fixed)
def windows_idx(s,yr,hashes):
 con=duckdb.connect(':memory:',config={'threads':'1','memory_limit':'800MB','preserve_insertion_order':'true'})
 con.execute("set timezone='UTC'")
 for year,month in [(yr-1,m) for m in range(10,13)]+[(yr,m) for m in range(1,13)]:
  arrays=[]
  files=[r for r in hashes if r['symbol']==IDX[s] and r['year']==year and r['month']==month]
  assert len(files)>0
  for row in files:
   file=W/'externo'/row['name']
   assert sha(file)==row['sha'],file
   arr=con.execute('select epoch_ms(timestamp) t,bid_price b,ask_price a from read_parquet(?)',[str(file)]).fetchnumpy()
   arrays.append([np.asarray(arr[c]) for c in 'tba'])
  # Encadenar por instante inicial de cada partición. Prohibido ordenar ticks para tapar inversiones.
  arrays.sort(key=lambda x:x[0][0])
  t,b0,a0=[np.concatenate(v) for v in zip(*arrays)]
  b=np.rint(b0*1000).astype('i8');a=np.rint(a0*1000).astype('i8')
  assert np.max(abs(b0*1000-b))<1e-6 and np.max(abs(a0*1000-a))<1e-6,file
  assert len(t)>0 and (np.diff(t)>=0).all() and (b>0).all() and (a>=b).all(),(file,(np.diff(t)<0).sum(),(a<b).sum())
  first=day(f'{year}-{month:02d}-01')
  last=day(f'{year+int(month==12)}-{month%12+1:02d}-01')
  assert first*DAY<=t[0]<=t[-1]<last*DAY,(file,iso(t[0]),iso(t[-1]))
  for d in range(first,last):
   j,k=t.searchsorted([d*DAY,(d+1)*DAY])
   yield d,(t[j:k],b[j:k],a[j:k])
 con.close()
def analyse_index(s,yr,hashes,coverage):
 first=day(f'{yr}-01-01');end=day(f'{yr+1}-01-01')
 def phase(d):return str(yr) if first<=d<end else 'warm'
 engine=clone(stream,make=clone(make,period=phase),period=phase)
 collect={tf:[] for tf in (5,15,60)}
 for d,q in windows_idx(s,yr,hashes):
  t,b,a=q;ok,_,cut,_=schedule(d);eligible=bool(ok and d>=first)
  tt=t[t<cut];gaps=np.diff(np.r_[d*DAY,tt,cut])
  row=dict(symbol=s,year=yr,day=str(date(d)),eligible=eligible,ticks=len(t),ticks_window=len(tt),gap_max_s=gaps.max()/1000,gaps_60=int((gaps>M).sum()),same_ms=int((np.diff(t)==0).sum()),median_spread=np.median(a-b) if len(t) else None)
  for tf in collect:
   f=bars(s,q,tf)
   if len(f):collect[tf].append(f)
   row['complete_'+str(tf)]=int(f.complete.sum()) if len(f) else 0
  coverage.append(row)
 panel_s=panel({tf:pd.concat(v,ignore_index=True) for tf,v in collect.items()})
 events=list(engine(panel_s.itertuples(index=False),'IMPULSE','base'))
 sig=[v for v in events if v['state']=='ENTRY_REQUESTED']
 days={v['day'] for v in sig}
 prices={d:tuple(u.copy() for u in q) for d,q in windows_idx(s,yr,hashes) if d in days}
 records=[]
 for cost in ['external','original']:
  def gate_ext(r,q,stress=False,fixed=None):return request(cost,s,r,q,stress,fixed)
  for v in sig:v['census']=gate_ext(v,prices[v['day']])['reason'] or 'eligible';v['paired']=None
  position=clone(run_rows,admit=gate_ext)
  trades,reject,_,_=position(sig,get=lambda name,d:prices[d])
  for v in trades:
   if not v['complete']:continue
   old=v['fee'];new=(v['entry']+v['exit_price'])*45/1e6*(1 if v['scenario']=='base' else 1.5) if cost=='external' else old
   v['admission_fee']=old;v['fee']=new;v['fee_r']=new/v['denominator']
   v['net_ticks']=v['side']*(v['exit_price']-v['entry'])-new
   v['net_r']=v['net_ticks']/v['denominator']
   u=I[s]['min']*I[s]['contract']*I[s]['tick']
   v['net_min_usd']=u*v['net_ticks'];v['risk_min_usd']=u*v['denominator']
   assert abs(v['net_r']-(v['gross_r']-v['spread_r']-v['limit_r']-v['slippage_r']-v['fee_r']))<1e-9
   for key in ['min_mark_r','max_mark_r','within_dd_r']:v.pop(key,None)
  print(s,yr,cost,len(events),len(sig),len(trades),len(reject),flush=True)
  for v in trades+reject:v['tariff']=cost
  records.append((trades,reject))
 for v in sig:v.pop('census',None)
 return events,records
def run():
 yr=int(sys.argv[2]);hashes=read(O/'index_files.json')
 assert sha(W/'indices.md')==read(O/'indices_lock.json')['hash']
 HOL.update(HOLIDAYS);schedule.cache_clear();allrows=[]
 for symbol in IDX:
  if len(sys.argv)>3 and sys.argv[3]=='resume' and symbol=='US Tech 100':
   def data(name):return pd.read_csv(O/('idx_ustech_'+name+str(yr)+'.csv'),float_precision='round_trip')
   e,t,r,cov=map(data,['origins','trades','rejections','coverage'])
   for mode in ('external','original'):
    rows=clone(agg,SELECT=[symbol])(yr,e,t[t.tariff==mode],r[r.tariff==mode],cov)
    for v in rows:v['tariff']=mode
    allrows+=rows
   continue
  orig=I[symbol];cov=[]
  I[symbol]=dict(orig,tick=.001,level=10*orig['level'],fee_ticks=20)
  try:e,models=analyse_index(symbol,yr,hashes,cov)
  finally:I[symbol]=orig
  for mode,(tx,r) in zip(['external','original'],models):
   tmp=pd.DataFrame(tx,columns=None if tx else ['instrument','scenario','timestamp','net_r','exit_time','complete','side','session'])
   rows=clone(agg,SELECT=[symbol])(yr,pd.DataFrame(e),tmp.astype({"complete":bool}),pd.DataFrame(r),pd.DataFrame(cov))
   for v in rows:v['tariff']=mode
   allrows+=rows
  for name,vals in [('origins',e),('trades',models[0][0]+models[1][0]),('rejections',models[0][1]+models[1][1]),('coverage',cov)]:csv(vals,'idx_'+IDX[symbol]+'_'+name+str(yr))
 csv(allrows,'idx_summary'+str(yr))
