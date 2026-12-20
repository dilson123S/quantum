import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
C=pl.col
room()
a=pl.read_parquet(O/'trajectory_results.parquet').filter(C('proposal')&(C('ttl')==0))
s=a.filter((C('geometry_id')=='G0_T0')&C('stop')).with_columns((C('exit_timestamp')//D).alias('exit_day'))
out=[]
for (d,),day in s.partition_by('exit_day',as_dict=True).items():
 room()
 tapes=[]
 for k in [d,d+1]:
  p=W/f'tape/{k}.bin'
  if p.exists():
   m=np.fromfile(p,'<i4').reshape(-1,4).astype('i8');m[:,0]+=k*D;tapes.append(m)
 raw=np.concatenate(tapes)
 for (j,),sub in day.partition_by('j',as_dict=True).items():
  ts,bid,ask=np.ascontiguousarray(raw[raw[:,1]==j][:,[0,2,3]].T)
  for r in sub.iter_rows(named=True):
   end=r['exit_timestamp'];side=r['side'];px=r['entry_price'];tp=r['target_price']
   prices=ask if side==-1 else bid
   k=ts.searchsorted(end)
   while prices[k]!=r['exit_price']:k+=1
   assert ts[k]==end
   for win in (15,30,60,120):
    limit=end+win*60000
    after=ts.searchsorted(limit,side='right')
    gaps=np.flatnonzero(np.diff(ts[k:after])>60000)
    last=after if not gaps.size else k+1+gaps[0]
    move=(prices[k:last]-px)*side
    idx=np.flatnonzero(move>=(tp-px)*side);be=np.flatnonzero(move>=0)
    touch=int(ts[k+idx[0]]) if idx.size else None
    full=not gaps.size and (ts[last-1]>=limit or (last<len(ts) and ts[last]-ts[last-1]<=60000))
    pre=move[:idx[0]+1] if idx.size else move
    out.append(dict(uid=r['uid'],id=r['id'],window=win,sl_ms=end,target_ms=touch,breakeven_ms=int(ts[k+be[0]]) if be.size else None,adverse_pre_target=float(-min(pre)),complete=bool(full)))
p=pl.DataFrame(out,infer_schema_length=None)
p.write_csv(O/'post_stop_none.csv')
print(p.group_by('window').agg(pl.len(),C('target_ms').count(),C('breakeven_ms').count(),C('complete').sum(),(C('target_ms').is_null()&~C('complete')).sum().alias('uncertain')).sort('window').rows())
y=p.join(a.select('uid','geometry_id','exit_reason','exit_timestamp','net_pnl','valid','native','holding_seconds'),on='uid')
inside=(C('exit_timestamp')<=C('sl_ms')+C('window')*60000)
target=C('target_ms').is_not_null()
z=y.group_by('geometry_id','window').agg(pl.len(),target.sum().alias('later_tp'),(target&C('valid')&(C('net_pnl')>0)).sum().alias('rescued'),(target&C('valid')&(C('net_pnl')>0)&inside).sum().alias('rescued_in_window'),((C('exit_reason')==1)&inside).sum().alias('alt_sl_by_window'),((C('exit_reason')==1)&(C('exit_timestamp')>C('sl_ms'))).sum().alias('delayed_sl'),(~inside&C('valid')).sum().alias('still_open'),(~C('valid')).sum().alias('unvalued'),((C('breakeven_ms').is_null())&C('complete')).sum().alias('never_returned'))
z.sort('geometry_id','window').write_csv(O/'window_overlap.csv')
stat('post_none')
