import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
C=pl.col
# Control opposite the archived direction, crossing ask at entry, bid at exit.
room()
a=pl.read_parquet(W/'paired.parquet').filter(C('ttl')==0)
b=a.filter(C('geometry_id')=='G0_T0')
rows=[]
for (d,),g in b.partition_by('day',as_dict=True).items():
 room()
 cache={}
 def quotes(j,k):
  if k not in cache:
   f=W/f'tape/{k}.bin'
   if not f.is_file():return None
   raw=np.fromfile(f,'<i4').reshape(-1,4);cache[k]=raw
  raw=cache[k];y=raw[raw[:,1]==j].astype('i8');y[:,0]+=k*D
  return np.ascontiguousarray(y[:,[0,2,3]].T)
 for (j,),group in g.partition_by('j',as_dict=True).items():
  ts,bid,ask=quotes(j,d)
  spec=load(F/'instruments.json')['terms'][SY[j]]
  for r in group.iter_rows(named=True):
   assert r['side']==-1
   t=r['entry_timestamp'];k=ts.searchsorted(t);entry=int(ask[k]);dist=int(r['atr']+.5);sl=entry-dist;tp=entry+int(dist*1.5+.5)
   loss=dist+spec['fee_ticks']+1
   obs=dict(uid=r['uid'],flip_fill=entry,flip_sl=sl,flip_tp=tp,flip_R=None,flip_end=None,status='gap_or_end')
   if bid[k]-sl<spec['level'] or tp-bid[k]<spec['level']:obs['status']='contract'
   elif loss*.01*spec['contract']*spec['min']>25:obs['status']='min'
   else:
    last=t
    for h in range(8):
     if h==0:times,y=ts[k:],bid[k:]
     else:
      q=quotes(j,d+h)
      if q is None:break
      times,y,_=q
     if not len(y):continue
     gaps=np.flatnonzero(np.diff(times,prepend=last)>60000)
     cross=np.flatnonzero((y<=sl)|(y>=tp));u=int(cross[0]) if len(cross) else len(y)
     missing=False
     for ii in gaps[gaps<=u]:
      start=int(times[ii-1]) if ii else last;end=int(times[ii]);day=start//D;weekday=(day+3)%7
      close,op,days=(1245,1330 if j==0 else 1325,2) if weekday==4 else (1259,1325 if j==0 else 1321,0)
      if weekday>4 or abs(start-day*D-close*60000)>60000 or abs(end-(day+days)*D-op*60000)>60000:missing=True;break
     if missing:break
     if u<len(y):
      end=int(times[u]);finance=entry*.001*((end+10800000)//D-(t+10800000)//D)
      obs.update(status='resolved',flip_R=(min(int(y[u]),tp)-entry-spec['fee_ticks']-finance)/loss,flip_end=end)
      break
     last=int(times[-1])
   rows.append(obs)
z=pl.DataFrame(rows,infer_schema_length=None);z.write_csv(O/'opposite_none.csv')
x=a.drop('flip','trend_R').join(z,on='uid').filter(C('flip_R').is_not_null())
x=x.with_columns(pl.when(C('ctx_trend5')>0).then(C('flip_R')).when(C('ctx_trend5')<0).then(C('base_R')).otherwise(0.).alias('trend_R'))
y=x.group_by('geometry_id','against_trend').agg(pl.len(),C('base_R','net_r','delta_R','flip_R','trend_R','abstain').mean(),((C('base_R')<0)&(C('net_r')<0)&(C('flip_R')>0)).sum().alias('reverse_positive_when_both_negative'))
y.sort('geometry_id','against_trend').write_csv(O/'direction_none.csv')
print(y.filter(C('geometry_id')=='G0_T0').rows())
stat('direction')
