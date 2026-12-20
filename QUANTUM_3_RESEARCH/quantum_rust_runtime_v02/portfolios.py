import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
import polars as pl
room()
k=['model','policy','test'];u=k+['uid'];c=pl.col
z=pl.read_csv(W/'audit.csv',infer_schema_length=10000,null_values=['NaN'],schema_overrides={'open_ids':pl.String})
y=pl.read_csv(W/'extra.csv',infer_schema_length=10000)
a=z.join(y.select(*u,'j','spread','reserve','slip','effective','minimum_short','budget',c('reserved').alias('sizing_reserve')),on=u,validate='1:1')
assert len(a)==len(z)
a.write_parquet('reserve_ledger.parquet')
r=pl.read_parquet(G/'results/ledger.parquet')
for current,base in [('S0_base-60','replica'),('S1_parity-0','G0_T0-0')]:
 sub=a.filter(c('test')==current)
 match=sub.join(r.filter(c('test')==base),on=['model','policy','uid'],suffix='_ref',validate='1:1')
 assert len(sub)==len(match)
 for key in ['lots','risk','fill_ticks','net','reason','closed_ms']:
  err=match.filter(~c(key).eq_missing(c(key+'_ref')))
  assert not len(err),(key,len(err),err.select('test','uid',key,key+'_ref').head(2).rows())
 print('OK',base,len(sub))
d=pl.read_csv(W/'days.csv',infer_schema_length=10000)
d.write_parquet('portfolio_intraday.parquet')
h=d.group_by(k).agg(c('cash').sort_by('day_i').last().alias('cash_final'),c('dd_pct','dd_usd','us','positions','margin','nominal').max(),c('dd_locked').any(),c('unresolved').sort_by('day_i').last())
m=a.group_by(k).agg((c('lots')>0).sum().alias('orders'),c('net').count().alias('closed'),c('net').sum().alias('net'),c('lots').filter(c('lots')>0).mean().alias('avg_lot'),c('risk','effective','cost').sum(),((c('minimum_short')==1)&(c('reason')==c('binding'))).sum().alias('min_budget'),((c('outcome')==4)&(c('lots')>0)).sum().alias('protect_close'),(c('reason')=='censored_path').sum().alias('hold_or_unknown'))
m=m.join(h,on=k).with_columns((c('orders')/84).alias('freq'),c('test').str.slice(0,2).alias('policy_s'),c('test').str.slice(3).alias('scenario'))
assert m.filter((c('cash_final')-10000-c('net')).abs()>1e-5).is_empty()
assert m.filter((c('policy_s')=='S4')&c('scenario').str.starts_with('spread')&(c('protect_close')>0)).is_empty()
m=m.join(m.filter(c('policy_s')=='S0').select('model','scenario',c('net').alias('net_S0')),on=['model','scenario']).with_columns((c('net_S0')-c('net')).alias('opportunity_cost'))
checks=a.group_by(k).agg(c('sizing_reserve').sum(),((c('lots')>0)&(c('sizing_reserve')>c('budget'))).sum().alias('float_boundary'),((c('lots')>0)&(c('sizing_reserve')-c('budget')>1e-8)).sum().alias('over_cent_fraction'))
assert checks['over_cent_fraction'].sum()==0
m=m.join(checks,on=k)
m.sort(k).write_csv('reserve_portfolio_comparison.csv')
matched=[]
for model in ['HybridV1','HybridP3']:
 for hzn in ('0','60'):
  x,y=[{x['uid']:x for x in a.filter((c('model')==model)&(c('test')==p+'_base-'+hzn)&(c('lots')>0)).to_dicts()} for p in ('S0','S4')]
  common=x.keys() & y.keys()
  assert all(x[i]['fill_ticks']==y[i]['fill_ticks'] and x[i]['closed_ms']==y[i]['closed_ms'] for i in common)
  assert all(y[i]['net'] is not None and x[i]['net'] is not None for i in common)
  both=sum(y[i]['net']-x[i]['net'] for i in common)
  drop=sum(x[i]['net'] for i in x.keys()-common if x[i]['net'] is not None)
  new=sum(y[i]['net'] for i in y.keys()-common if y[i]['net'] is not None)
  matched.append(dict(model=model,neural=hzn,common=len(common),smaller=sum(y[i]['lots']<x[i]['lots'] for i in common),bigger=sum(y[i]['lots']>x[i]['lots'] for i in common),net_common=both,removed=len(x)-len(common),removed_net=drop,added=len(y)-len(common),added_net=new,total=both-drop+new))
  matched[-1].update(incomplete_S0=sum(i['net'] is None for i in x.values()),incomplete_S4=sum(i['net'] is None for i in y.values()))
print('matched',matched,'boundary',checks['float_boundary'].sum())
write('reserve_matched.csv',matched)
print(m.filter(c('scenario').str.starts_with('base') &c('policy_s').is_in(['S0','S4'])).sort(k).select('model','test','orders',c('avg_lot','net','dd_pct').round(4)).rows())
log('books')
