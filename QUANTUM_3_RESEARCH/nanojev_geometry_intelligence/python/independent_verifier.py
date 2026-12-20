import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
C=pl.col
# Independent reader: numpy, Polars and raw quotes. No simulator or ML import.
def verify():
 room()
 for name,digest in load(F/'seal.json').items():assert hashfile(F/name)==digest
 piv=pl.read_parquet(O/'confirmed_pivots.parquet')
 for (j,k,w,side),group in piv.partition_by('j','timeframe','left_bars','pivot_type',as_dict=True).items():
  bars=np.fromfile(W/f'b{j}_{k}.bin','<f8').reshape(-1,6)
  t=bars[:,0];p=bars[:,2 if side=='high' else 3]
  i=t.searchsorted(group['pivot_timestamp'].to_numpy())
  assert np.array_equal(t[i+w],group['confirmation_timestamp'])
  assert np.array_equal(p[i],group['pivot_price'])
  for shift in range(-w,w+1):
   if shift:assert (p[i]>p[i+shift]).all() if side=='high' else (p[i]<p[i+shift]).all()
 print('OK pivot prices, strict extremum and confirmation:',len(piv),flush=True)
 l=pl.scan_parquet(O/'structural_levels.parquet')
 assert l.filter((C('available_timestamp')>C('id')//10)|(C('last_touch_timestamp')>C('id')//10)).select(pl.len()).collect().item()==0
 print('OK levels available at decision')
 a=pl.read_parquet(O/'trajectory_results.parquet');b=a.filter(C('valid'))
 assert b.filter((C('gross_pnl')-C('costs')-C('net_pnl')).abs()>1e-6).is_empty()
 assert b.filter((C('ttl')==0)&(C('exit_reason')==3)).is_empty()
 u=np.where(b['j'].to_numpy()==0,1.0,.01)
 carry=((b['exit_timestamp'].to_numpy()+10800000)//D-(b['entry_timestamp'].to_numpy()+10800000)//D)*.001*b['entry_price'].to_numpy()
 net=((b['exit_price']-b['entry_price'])*b['side']-b['fee_ticks']).to_numpy()-carry
 assert np.allclose(net*u*b['volume'].to_numpy(),b['net_pnl'],atol=1e-6)
 print('OK net, spread, TP cap, financing, no TIME on NONE:',len(b),flush=True)
 checked=0;official=0
 for (d,),group in b.partition_by('day',as_dict=True).items():
  room()
  # Include future tape only for verification, never for choosing a candidate.
  r=[]
  for day in range(d,group['exit_timestamp'].max()//D+1):
   f=W/f'tape/{day}.bin'
   if f.exists():
    y=np.fromfile(f,'<i4').reshape(-1,4).astype('i8');y[:,0]+=D*day;r.append(y)
  tape=np.concatenate(r)
  for (j,),by in group.partition_by('j',as_dict=True).items():
   ts,bid,ask=np.ascontiguousarray(tape[tape[:,1]==j][:,[0,2,3]].T)
   for (uid,),b0 in by.partition_by('uid',as_dict=True).items():
    req=b0['request'][0];s=b0['side'][0];i=ts.searchsorted(req+1000)
    assert req+1000<=ts[i]<=req+6000
    entry=(ask if s==1 else bid)[i];prices=bid if s==1 else ask
    assert (b0['entry_timestamp']==ts[i]).all() and (b0['entry_price']==entry).all()
    cache={}
    for row in b0.select('geometry_id','ttl','stop_price','target_price','exit_timestamp','exit_reason','exit_price','atr','mfe','mae','proposal').iter_rows():
     g,h,sl,tp,end,why,price,atr,mfe,mae,prop=row
     if g=='G0_T0':
      distance=int(atr+.5)
      assert (sl,tp)==(entry-s*distance,entry+s*int(1.5*distance+.5))
      official+=int(prop and h==60)
     k=sl,tp,h
     if k not in cache:
      ix=ts.searchsorted(end,side='right')
      z=prices[i:ix];hit1=(z-sl)*s<=0;hit2=(z-tp)*s>=0;hit=hit1|hit2
      if h:hit|=ts[i:ix]>=req+h*60000
      assert hit.any()
      first=hit.argmax();out=1 if hit1[first] else 2 if hit2[first] else 3
      x=(z[:first+1]-entry)*s/abs(sl-entry)
      cache[k]=(ts[i+first],out,tp if out==2 else z[first],max(0,x.max()),max(0,-x.min()))
     t,w,v,f,m=cache[k]
     assert (t,w,v)==(end,why,price) and abs(f-mfe)<1e-8 and abs(m-mae)<1e-8,(uid,row,cache[k])
     checked+=1
  del tape,r
 assert checked==len(b) and official==1400
 print('OK first fill and barrier, ordered ticks and excursions:',checked,'including V1 G0 TIME60',official,flush=True)
 room()
 m=np.loadtxt(W/'jobs.txt',delimiter=',',usecols=(0,2),dtype=int)
 a=pl.scan_parquet(O/'ledger.parquet').filter(C('reason')=='accepted').collect()
 assert a.unique(['model','policy','test','uid']).height==len(a)
 for (j,),part in a.join(pl.DataFrame({'uid':m[:,0],'j':m[:,1]}),on='uid',validate='m:1').partition_by('j',as_dict=True).items():
  spec=load(F/'instruments.json')['terms'][SY[j]];step=spec['step']
  lim=np.minimum(part['available'].to_numpy()/part['loss_per_lot'].to_numpy(),spec['max'])
  lim=np.minimum(lim,part['free_before'].to_numpy()*spec['leverage']/(part['fill_ticks'].to_numpy()*spec['contract']*.01))
  assert np.allclose(np.floor(lim/step+1e-10)*step,part['lots'],atol=1e-8)
  assert np.allclose(part['lots']*part['loss_per_lot'],part['risk'])
 assert a.filter((C('risk')>C('requested')+1e-7)|(C('requested')>pl.min_horizontal(C('cash'),C('equity'))*.0025+1e-7)).is_empty()
 print('OK volume and risk, unique admissions:',len(a))
 print('OK no native/control divergences:',len(csvread(O/'divergences.csv')),len(csvread(O/'portfolio_divergences.csv')))
 assert not csvread(O/'divergences.csv') and not csvread(O/'portfolio_divergences.csv')
 stat('independent');print('VERIFIED')
if __name__=='__main__':verify()
