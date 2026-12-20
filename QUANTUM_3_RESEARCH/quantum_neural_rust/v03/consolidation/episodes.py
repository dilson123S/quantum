"""Post-outcome dependence audit on the two authorized training folds only."""
import os,sys,io,subprocess,json,hashlib,math,time,csv
from pathlib import Path
P=Path(__file__).resolve().parent; V=P.parent; W=V.parent; A=W/'results';R=P/'evidence'
os.environ.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',TEMP=str(V/'scratch'),TMP=str(V/'scratch'))
import psutil
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
assert sys.flags.isolated and sys.dont_write_bytecode
import numpy as np, pyarrow as pa,pyarrow.parquet as pq
pa.set_cpu_count(1);pa.set_io_thread_count(1)
import datetime as dt
from zoneinfo import ZoneInfo
NY=ZoneInfo('America/New_York')
def stamp(s):return int(dt.datetime.fromisoformat(s[:10]).replace(tzinfo=dt.timezone.utc).timestamp()*1000)
def groups(a):
 v,c=np.unique(a,return_counts=True)
 return len(v),int(c.max()),float(c.max()/len(a)),float(len(a)**2/(c.astype('f8')@c))
def write(name,rows):
 with (R/(name+'.csv')).open('w',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def extract(f):
 t0=stamp('2026-01-01');t1=stamp(['2026-03-01','2026-05-01'][f])-180*60000
 columns='observation_id request entry_ms exit_ms side why net_r gross_r mfe mae ret15 ret30 ret60 ret90 execution_cost'.split()
 # Limit physical reads to the first four months. Use the original all-finite paired training mask.
 y=pq.read_table(A/'economic_experiences.parquet',columns=columns,filters=[('request','>=',t0),('request','<',t1),('action','>',0)],use_threads=False)
 a={k:y[k].to_numpy() for k in columns};del y
 ix=np.lexsort((-a['side'],a['observation_id']))
 assert np.all(a['observation_id'][ix[::2]]==a['observation_id'][ix[1::2]]) and np.all(a['side'][ix[::2]]==1)
 good=np.logical_and.reduce([np.isfinite(a[k]) for k in columns]+[a['why']>0])[ix].reshape(-1,2).all(1)
 idx=ix[np.repeat(good,2)]
 assert len(idx)==2*[28342,63751][f]
 return {k:v[idx] for k,v in a.items()}
def run():
 summary=[];concentration=[];days=[];pair_stats=[]
 for f in [0,1]:
  a=extract(f);n=len(a['request']);print('training',f,n//2,flush=True)
  t=a['request'].astype('i8');day=t//86400000;asset=a['observation_id']%10
  starts=a['entry_ms'].astype('i8');ends=a['exit_ms'].astype('i8')+1
  assert (starts>t).all() and (ends>starts).all()
  session=np.where(t%86400000<420*60000,0,1)
  for dd in np.unique(day):
   d=dt.datetime.fromtimestamp(int(dd)*86400,dt.timezone.utc)
   start=int(dt.datetime(d.year,d.month,d.day,9,30,tzinfo=NY).timestamp()*1000)
   session[(day==dd)&(t>=start)]=2
  rr=a['net_r'];mass=np.ones(n)/n
  for kind in ['actual','targets60','eligibility90']:
   if kind=='actual':b,e,h=starts,ends,60
   else:
    h=60 if kind=='targets60' else 90
    b,e=t,t+h*60000
   data=np.column_stack([a['observation_id'],t,b,e,asset,a['side'],session,np.full(n,h)]).astype('i8')
   buff=io.BytesIO();np.savetxt(buff,data,delimiter=',',fmt='%d')
   p=subprocess.run([str(P/'episode_engine.exe')],input=buff.getvalue(),stdout=subprocess.PIPE,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
   lines,raw=p.stdout.split(b'\n',1);cols=lines.decode().split(',')
   x=np.fromstring(raw.replace(b',',b'\n').decode(),sep='\n').reshape(-1,len(cols))
   z={k:x[:,i].astype('i8' if k!='weight' else 'f8') for i,k in enumerate(cols)}
   assert len(x)==n
   order=np.lexsort((-z['side'],z['id']))
   assert np.array_equal(z['id'][order],a['observation_id']) and np.array_equal(z['side'][order],a['side'])
   for k in z:z[k]=z[k][order]
   labels={'block':z['block60'],'episode':z['episode'],'asset_episode':z['episode_asset']*10+asset,'session_day':day*10+session,'day':day,'instrument':asset,'side':a['side']}
   wt=z['weight'];assert np.allclose(np.bincount(z['block60']-min(z['block60']),weights=wt)[np.unique(z['block60'])-min(z['block60'])],1)
   for key,v in labels.items():
    ng,peak,share,neff=groups(v)
    concentration.append(dict(fold=f,interval=kind,key=key,groups=ng,largest_n=peak,largest_share=share,kish_concentration=neff))
   ui=asset>0
   summary.append(dict(fold=f,interval=kind,contexts=n//2,label_sides=n,blocks=len(np.unique(z['block60'])),asset_blocks=len(np.unique(z['block60']*10+asset)),
    components=z['episode'].max(),asset_components=len(np.unique(labels['asset_episode'])),max_chain=groups(z['episode'])[1],median_overlaps=np.median(z['overlap']),median_same=np.median(z['overlap_same']),median_related=np.median(z['overlap_other_us'][ui]),share_related=np.mean(z['overlap_other_us'][ui]>0),overlap_pairs=z['overlap'].sum()//2,other_us_pairs=z['overlap_other_us'].sum()//2))
   if kind=='actual':
    w=wt/wt.sum()
    for k in np.unique(day):
     v=day==k
     days.append(dict(fold=f,day=str(dt.date(1970,1,1)+dt.timedelta(days=int(k))),contexts=int(v.sum()//2),weight=mass[v].sum(),capped_weight=w[v].sum(),mean_label_R=rr[v].mean(),delta_leave_day=rr.mean()-rr[~v].mean(),ev_target_squared_mass=(rr[v]**2).sum()/(rr**2).sum()))
    for key,groups_ in [('asset',asset),('direction',a['side']),('session',session),('all',np.zeros(n,int))]:
     for v in np.unique(groups_):
      mask=groups_==v
      pair_stats.append(dict(fold=f,dimension=key,category=v,label_sides=mask.sum(),share=mass[mask].sum(),capped_share=w[mask].sum(),mean_R=rr[mask].mean(),capped_R=np.average(rr[mask],weights=w[mask]),target_m2=(rr[mask]**2).mean(),capped_m2=np.average(rr[mask]**2,weights=w[mask])))
    for k in range(1,4):
     other=(asset>0)&(asset!=k);left=asset==k
     nb=np.sort(b[other]).searchsorted(e[left])-np.sort(e[other]).searchsorted(b[left],side='right')
     assert np.array_equal(nb,z['overlap_other_us'][left])
    pq.write_table(pa.table(z),R/f'episodes_train_{f}.parquet',compression='zstd')
   print(summary[-1],flush=True)
   del data,x,p,buff,z,raw
 write('dependence',summary);write('concentration',concentration);write('influence_by_day',days);write('sample_mass',pair_stats)
 print('PASS independent overlap and fixed-block exposure checks')
if __name__=='__main__':run()
