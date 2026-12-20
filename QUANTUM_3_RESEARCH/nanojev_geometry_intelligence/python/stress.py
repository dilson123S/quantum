import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
C=pl.col
room()
ref=pl.read_parquet(O/'trajectory_results.parquet').filter(C('proposal')&(C('ttl')==0))
z=pl.scan_csv(W/'stress_path.csv',null_values=['NaN','nan'],schema_overrides={k:pl.Float64 for k in ['gross_pnl','net_pnl','net_r','volume','costs','fin_ticks','spread_ticks','fee_ticks','loss_per_lot','initial_risk_usd','cap_ticks','slip_ticks','mfe','mae','holding_seconds']}).collect()
bad=ref.filter(C('availability')=='contract').select('uid','geometry_id')
if bad.height:
 original=z.filter(C('geometry_id')=='G0_T0').drop('geometry_id','availability')
 replace=bad.join(original,on='uid').filter(C('stress')!='integral3').with_columns(pl.lit('contract').alias('availability'))
 z=pl.concat([z.join(replace.select('uid','geometry_id','stress'),on=['uid','geometry_id','stress'],how='anti'),replace.select(z.columns)])
z=z.join(ref.select('uid','geometry_id',C('valid').alias('valid0'),C('net_r').alias('ref_R'),C('net_pnl').alias('ref_usd'),C('stop_price').alias('s0'),C('target_price').alias('t0')),on=['uid','geometry_id'],validate='m:1')
assert len(z)==9*len(ref)
assert not z.filter((C('stress')!='integral3')&((C('s0')!=C('stop_price'))|(C('t0')!=C('target_price')))&(C('availability')!='contract')).height
valid=C('valid0')&C('net_r').is_finite()&~C('censored')&(C('volume')>0)
z.with_columns(valid.fill_null(False).alias('paired')).group_by('stress','geometry_id').agg(pl.len(),C('paired').sum(),C('censored').sum(),(C('availability')=='ok').sum().alias('defined'),(C('exit_reason')==-1).sum().alias('contract'),(C('exit_reason')==-3).sum().alias('crossed_during_wait'),(C('entry_timestamp')==0).sum().alias('no_quote'),(C('nights')>0).sum().alias('overnight'),(C('gap_ms')>60000).sum().alias('gap'),C('net_r','ref_R','net_pnl','ref_usd','costs','holding_seconds').filter(C('paired')).mean(),(C('net_r')-C('ref_R')).filter(C('paired')).mean().alias('delta_R')).sort('geometry_id','stress').write_csv(O/'stress_results.csv')
stat('stress');del z
room()
a=pl.read_parquet(O/'ledger.parquet').filter(C('test')!='replica')
k=['model','policy','uid','ttl']
a=a.with_columns(C('test').str.split('-').list.last().alias('ttl'))
base=a.filter(C('test').str.starts_with('G0_T0-')).select(*k,*[C(x).alias(x+'0') for x in ['reason','net','risk','closed_ms']])
z=a.join(base,on=k,validate='m:1')
ok=(C('reason')=='accepted')&C('net').is_not_null()
old=(C('reason0')=='accepted')&C('net0').is_not_null()
both=ok&old
more=ok&~old
less=old&~ok
dd=more&(C('reason0')=='dd_latched')
lost=less&(C('reason')=='dd_latched')
delta=C('net')-C('net0')
agg=z.group_by('model','policy','test').agg(both.sum().alias('common'),delta.filter(both).sum().alias('common_delta'),((C('net')/C('risk')-C('net0')/C('risk0'))*pl.min_horizontal(C('risk0'),C('risk'))).filter(both).sum().alias('matched_budget_delta'),more.sum().alias('added'),C('net').filter(more).sum().alias('gain_added'),less.sum().alias('lost'),C('net0').filter(less).sum().alias('net_lost'),dd.sum().alias('dd_add'),C('net').filter(dd).sum().alias('dd_added_net'),lost.sum().alias('dd_lost'),C('net0').filter(lost).sum().alias('dd_lost_net'),(C('net').filter(ok).sum()-C('net0').filter(old).sum()).alias('book_delta'),C('streak').max(),(C('streak')>=3).sum().alias('after_streak'))
assert not agg.filter((C('common_delta')+C('gain_added')-C('net_lost')-C('book_delta')).abs()>1e-6).height
agg.sort('model','policy','test').write_csv(O/'attribution_common.csv')
# Contemporaneous index co-movement and interaction with portfolio restrictions, descriptive only.
s=pl.read_parquet(W/'eval.parquet').select('sym','request','ctx_lr5').filter(C('sym')!=0).pivot(on='sym',index='request',values='ctx_lr5').drop_nulls()
print('corr',len(s),np.corrcoef(s.select('1','2','3').to_numpy().T))
s.select('1','2','3').corr().write_csv(O/'index_correlation.csv')
d=pl.read_parquet(O/'daily.parquet').group_by('model','policy','test').agg(C('us','positions','negative_count','worst_day','negative_usd').max(),(C('positions')>=2).sum().alias('concurrent_days'))
d.sort('model','policy','test').write_csv(O/'portfolio_stress.csv')
stat('paired')
