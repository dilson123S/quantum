import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
from contextlib import closing
import quantum_rust_core as core
def ro(p):return closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,isolation_level=None,timeout=.03))
def demo():
 t=1797611400000
 with ro(E/'run/demo.sqlite') as db:
  f=json.loads(db.execute('select terms from reviews where ticket=700018').fetchone()[0]);f.pop('account')
  net,legs=db.execute('select net,info from deals where ticket=700018').fetchone()
 with ro(V/'live/stream.sqlite') as db:
  rr=db.execute('select k,raw from bars where j=2 and t<=? order by t',(t,)).fetchall()
  chunks=db.execute('select lo,sha from chunks where hi<=? order by lo',(t,)).fetchall() if False else db.execute('select * from chunks where hi<=? order by lo',(t,)).fetchall()
  pay=json.loads(db.execute('select payload from forecasts where t=? and j=2',(t,)).fetchone()[0])[0]
 hist=[]
 for lo,hi,digest,at in chunks:
  file=V/'live/quotes'/f'{lo}.npz';assert hashfile(file)==digest and at<=f['native_stamp']
  with np.load(file) as z:q=z['arr_2'].astype('i8')
  q[:,0]+=lo;hist.append(q)
 h=np.concatenate(hist);assert h[:,0].max()<t
 h[h[:,0]>=t-300000].astype('<i8').tofile(W/'demo_ticks.bin')
 raw=np.array(core.build_bars(*np.ascontiguousarray(h.T),60000));raw=raw[raw[:,9]==1]
 seed=load(V/'consolidation/initial_H1.json')
 print('seed',str(list(seed)[:4]),flush=True)
 for k in (1,5,15,60):
  a=raw if k==1 else np.array([json.loads(x) for i,x in rr if i==k])
  if k==60:
   from_seed=seed.get('bars',seed)
   if isinstance(from_seed,dict):from_seed=from_seed.get('US SP 500',from_seed.get('2',[]))
   if len(from_seed)==4:from_seed=from_seed[2]
   if len(from_seed)>0:
    prior=np.array(from_seed,dtype='f8')
    a=np.vstack([prior[prior[:,1]<a[0,1]],a])
  assert a[-1,1]<=t
  z=np.asarray(core.atr(np.ascontiguousarray(a[:,2:6])))
  if k==5:assert z[-1]==f['decision']['atr']
  np.column_stack((a[:,1:6],z)).astype('<f8').tofile(W/f'b4_{k}.bin')
 d=f['decision'];w=math.floor(d['atr']+.5);legs=json.loads(legs)
 assert f['sl']==f['reference']+w and f['tp']==f['reference']-(3*w+1)//2
 dct=dict(ticket=700018,scope='diagnóstico aislado sin ajuste',before=f,prediction=pay,contract=load(X/'contracts.json')['terms'][SY[2]],width_ticks=w,reference_ticks=f['reference'],requested_ticks=f['executed_quote'],stop_at_reference=w,stop_at_request=f['sl']-f['executed_quote'],effective_stop=f['sl']-round(100*legs[0]['price']),effective_target=round(100*legs[0]['price'])-f['tp'],effective_risk=round(2.3*(f['sl']/100-legs[0]['price']+.02),5),after=dict(net=net,deals=legs))
 dump(O/'first_demo_trade_audit.json',dct)
def main():
 room();stat('audit:start')
 files=[R/'market_sequences.parquet',R/'neural.parquet',R/'economic_experiences.parquet',V/'results/expert_selection.csv',X/'cache/proposals.csv',X/'cache/jobs.txt',H/'motor.rs',H/'estudio.rs',H/'tapes.csv',J/'rust_core/src/features.rs']
 n=pl.read_parquet(files[1]).filter(pl.col('model')=='Neural').select('observation_id','fold','side','buy','sell','buy_raw','sell_raw')
 p3=pl.read_csv(files[3],infer_schema_length=0).select(pl.col('observation_id').cast(pl.Int64),'expert',pl.col('P3').cast(pl.Int64),pl.col('P3_buy','P3_sell').cast(pl.Float64))
 a=pl.read_parquet(files[0]).with_row_index('seq').join(n,on='observation_id',validate='1:1').join(p3,on='observation_id',validate='1:1').sort('observation_id')
 assert len(a)==76483
 assert (a['side']==pl.when(pl.max_horizontal('buy','sell')<.10).then(0).when(pl.col('buy')>=pl.col('sell')).then(1).otherwise(-1).alias('decision').pipe(lambda x:a.select(x)['decision'])).all()
 a.write_parquet(W/'eval.parquet');a.select('observation_id','request','sym','atr','side','P3','fold').write_csv(W/'eval.csv',include_header=False)
 q=np.load(W/'m1.npy')
 for j in range(4):
  for k in (1,5,15,60):
   room()
   if k==1:
    bar=q[q[:,0]==j,2:7]
   else:
    path=R/f'features_{j}_{k}.parquet';files.append(path)
    z=pl.read_parquet(path);bar=z.select('close_time','open','high','low','close').to_numpy()
   atr=np.asarray(core.atr(np.ascontiguousarray(bar[:,1:])))
   if k!=1:
    assert np.allclose(atr,z['atr'].to_numpy(),equal_nan=True,rtol=0,atol=0)
   np.column_stack((bar,atr)).astype('<f8').tofile(W/f'b{j}_{k}.bin')
 dump(F.parent/'results/inputs.json',{f.relative_to(L).as_posix():hashfile(f) for f in files})
 pl.read_csv(X/'cache/proposals.csv',infer_schema_length=0).write_parquet(O/'proposals_frozen.parquet')
 demo();stat('audit:end')
if __name__=='__main__':main()
