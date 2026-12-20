import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
C=pl.col
from collections import defaultdict
room()
out=O/'viewer';out.mkdir(exist_ok=True)
def js(d):
 return json.dumps(d,separators=(',',':'),allow_nan=False,ensure_ascii=False)
def send(path,v):path.write_text(v,encoding='utf8')
def clean(row):
 return [x if not isinstance(x,float) else (round(x,6) if math.isfinite(x) else None) for x in row]
def emit():
 a=pl.read_parquet(W/'eval.parquet').select('day_i','observation_id','sym','request','side','buy_raw','sell_raw','buy','sell','atr','P3','expert').sort('request','sym')
 b=pl.read_parquet(W/'sides.parquet').select('id','side','entry','sl','tp','reason','exit','mfe','mae','net_r','fill_ms','end_ms')
 sides={(r[0],r[1]):clean(r[2:]) for r in b.iter_rows()}
 p=pl.read_parquet(O/'confirmed_pivots.parquet').filter(C('j')<4).sort('confirmation_timestamp')
 times=[np.fromfile(W/f'b{j}_5.bin','<f8').reshape(-1,6) for j in range(4)]
 pivs=[p.filter(C('j')==j).select('confirmation_timestamp','pivot_timestamp','timeframe','right_bars','pivot_type','pivot_price') for j in range(4)]
 z=pl.read_parquet(O/'trajectory_results.parquet')
 q=pl.read_parquet(O/'ledger.parquet').filter((C('policy')=='Flexible')&(C('test')!='replica')&C('model').is_in(['HybridV1','HybridP3']))
 by={(m,u,g):clean(rr) for m,u,g,*rr in q.select('model','uid','test','reason','lots','risk','net').iter_rows()}
 cs=defaultdict(list)
 for r in z.select('id','uid','side','geometry_id','ttl','availability','entry_price','stop_price','target_price','exit_reason','exit_price','mfe','mae','volume','initial_risk_usd','net_pnl','net_r','holding_seconds','exit_timestamp','proposal','P3').iter_rows():
  i,u,s,g,h,*rest=r
  k=f'{g}-{h}';cs[i,s].append([g,h,*clean(rest[:-2]),by.get(('HybridV1',u,k)),by.get(('HybridP3',u,k))])
 lev=pl.scan_parquet(O/'structural_levels.parquet').filter(~C('broken_status')|C('recovered')).select('id','price','timeframe','source','high','distance_atr').collect().sort(C('distance_atr').abs()).group_by('id','high',maintain_order=True).head(3)
 levels=defaultdict(list)
 for i,price,tf,src,high,d in lev.iter_rows():levels[i].append([price,tf,src,high])
 manifest=[]
 for (day,),df in a.partition_by('day_i',as_dict=True).items():
  if day%7==0:room()
  date=dt.date(1970,1,1)+dt.timedelta(days=day)
  manifest.append([day,str(date),len(df),df.filter(C('side')!=0).height])
  candles=[];piv=[];items=[]
  for j,t in enumerate(times):
   start=t[:,0].searchsorted(day*D);last=t[:,0].searchsorted((day+1)*D)
   # context and display only, never fed back into a predictor
   candles.append(t[max(0,start-45):last+290,:5].tolist())
   p=pivs[j];n=p['confirmation_timestamp'].search_sorted(day*D);m=p['confirmation_timestamp'].search_sorted((day+1)*D)
   hist=p.head(n).group_by('timeframe','right_bars','pivot_type').tail(3)
   piv.append(pl.concat([hist.select(p.columns),p.slice(n,m-n)]).sort('confirmation_timestamp').rows())
  for _,i,j,t,s,*r in df.iter_rows():
   items.append([i,j,t,s,*clean(r),levels.get(i,[]),[[sides[i,k],cs.get((i,k),[])] for k in [-1,1]]])
  send(out/f'{day}.js','window.loaded('+str(day)+','+js([items,candles,piv])+')')
 send(out/'index.js','const days='+js(manifest)+',names='+js(SY)+';')
 send(O/'NanoJev_Geometry_Intelligence.html',(P/'web/index.html').read_text(encoding='utf8'))
 print('Sessions, events, signals:',len(manifest),sum(r[2] for r in manifest),sum(r[3] for r in manifest))
 stat('dashboard')
if __name__=='__main__':emit()
