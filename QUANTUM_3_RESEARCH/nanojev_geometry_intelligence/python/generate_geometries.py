import sys,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
def table(name):return pl.read_csv(W/(name+'.csv'),infer_schema_length=20000,null_values=['NaN','nan'])
def emit():
 room();stat('structure')
 for name,out in [('piv','confirmed_pivots'),('levels','structural_levels'),('context','structural_context'),('inv','invalidation_candidates')]:
  room()
  df=pl.scan_csv(W/(name+'.csv'),infer_schema_length=10000,null_values=['NaN','nan'])
  if name=='piv':df=df.with_columns(pl.col('j').cast(pl.String).str.strip_chars().cast(pl.Int64)).with_columns(pl.col('j').replace_strict(dict(enumerate(SY+['Demo SP']))).alias('instrument'))
  df.sink_parquet(O/(out+'.parquet'))
 table('noise').write_csv(O/'volatility_noise.csv')
 ctx=table('context')
 d=load(O/'first_demo_trade_audit.json');uid=17976114000002
 d['structure']=ctx.filter(pl.col('id')==uid).to_dicts()
 d['levels']=pl.scan_parquet(O/'structural_levels.parquet').filter(pl.col('id')==uid).collect().to_dicts()
 d['pivots']=pl.scan_parquet(O/'confirmed_pivots.parquet').filter(pl.col('j')==4).group_by('timeframe','right_bars','pivot_type').tail(2).collect().sort('confirmation_timestamp').to_dicts()
 d['invalidation']=table('inv').filter((pl.col('id')==uid)&(pl.col('side')==-1)).to_dicts()
 d['noise']=table('noise').filter(pl.col('id')==uid).to_dicts()
 dump(O/'first_demo_trade_audit.json',d)
def data():
 room()
 a=pl.read_parquet(W/'eval.parquet').rename({'observation_id':'id','side':'v1'})
 pairs=a.select('id','request','sym','symbol','atr','v1','fold','day_i','buy','buy_raw','sell','sell_raw','P3','expert','P3_buy','P3_sell','ctx_trend5').join(pl.DataFrame({'side':[1,-1]}),how='cross')
 # Side independently valued at both executable prices. An archived decision is never replaced.
 z=pairs.join(table('paths0'),on=['id','side'],how='left',validate='1:1')
 ref=pl.read_parquet(R/'economic_experiences.parquet',columns=['observation_id','action','why','entry','entry_ms','exit','exit_ms','sl','tp']).filter(pl.col('action')!=0).rename({'observation_id':'id'}).with_columns(pl.when(pl.col('action')==1).then(1).otherwise(-1).alias('side'))
 y=z.join(ref,on=['id','side'],suffix='_ref')
 same=(pl.col('why')==pl.col('reason'))&pl.all_horizontal([pl.col(l)==pl.col(r) for l,r in [('entry','entry_ref'),('fill_ms','entry_ms'),('sl','sl_ref'),('tp','tp_ref'),('end_ms','exit_ms'),('exit','exit_ref')]])
 fail=y.filter((pl.col('why')>0)&~same.fill_null(False))
 fail.write_csv(O/'divergences.csv');print('original',len(z),'complete',y.filter(pl.col('why')>0).height,'fail',len(fail),flush=True)
 assert not fail.height
 z=z.with_columns((pl.col('request')//3600000).alias('hour'),(pl.col('request')<1780272000000).alias('may'),(pl.col('v1')==pl.col('side')).alias('proposal'))
 z.write_parquet(W/'sides.parquet')
 s=z.filter((pl.col('fold')==0)&pl.col('mae15').is_not_null()&(pl.col('request')+15*60000<1782864000000))
 out=[];valid=True
 for (j,side),g in s.partition_by('sym','side',as_dict=True).items():
  parts=[g.filter(pl.col('may')==b) for b in (True,False)]
  m,n=[np.median(x['mae15'].to_numpy()) for x in parts]
  blocks=[x['hour'].n_unique() for x in parts]
  ok=abs(n/m-1)<=.2 and min(blocks)>=100
  valid=bool(valid and ok)
  out.append(dict(j=j,side=side,may=m,june=n,block_may=blocks[0],block_june=blocks[1],stable=bool(ok),**{f'q{p}':float(np.percentile(g['mae15'].to_numpy(),p)) for p in [50,70,85]}))
 assert len(out)==8
 pl.DataFrame(out).write_csv(O/'noise_stability.csv');print('G5',valid,flush=True)
 x=z.join(table('inv').drop('entry'),on=['id','side'],how='left').filter(pl.col('proposal')|(pl.col('P3')==pl.col('side'))).join(table('noise').select('id','buffer','spread'),on='id')
 assert x.filter(pl.col('proposal')).height==1407
 props=pl.read_parquet(O/'proposals_frozen.parquet').filter(pl.col('model').is_in(['HybridV1','HybridP3'])&(pl.col('expert')!='Core')).with_columns(pl.col('id').str.slice(2).cast(pl.Int64),pl.col('side','uid').cast(pl.Int64))
 x=x.join(props.select('id','side','uid').unique(),on=['id','side'],how='left').join(pl.DataFrame(out).rename({'j':'sym'}),on=['sym','side'])
 print('union',len(x),'n_uid',x['uid'].n_unique(),'missing',x['uid'].null_count())
 assert not x['uid'].null_count() and len(x)==x['uid'].n_unique()
 x=x.sort('uid');x.write_parquet(W/'signals.parquet')
 x.select('uid','id','atr','level5','level15','opposite','buffer','q50','q70','q85').write_csv(W/'params.csv',include_header=False,null_value='NaN')
 ids=set(x['uid'].to_list());jobs=[]
 for r in csv.reader((X/'cache/jobs.txt').open()):
  if int(r[1])&15:jobs.append(list(map(int,r)))
 assert len(jobs)==len(ids)+71
 (W/'jobs.txt').write_text(''.join(','.join(map(str,r))+'\n' for r in jobs))
 (W/'g5.txt').write_text(str(int(valid)))
 stat('prepare')
if __name__=='__main__':emit();data()
