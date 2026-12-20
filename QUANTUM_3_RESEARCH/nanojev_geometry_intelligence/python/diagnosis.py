import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
from generate_geometries import table
C=pl.col
def audit():
 room()
 a=pl.read_parquet(W/'sides.parquet');ctx=pl.read_parquet(O/'structural_context.parquet').filter(C('radius')==2)
 for k in (1,5,15,60):
  a=a.join(ctx.filter(C('timeframe')==k).select('id',C('atr').alias(f'atr{k}'),C('trend').alias(f'structure{k}')),on='id',how='left')
 source=pl.read_parquet(O/'proposals_frozen.parquet').filter(C('model').is_in(['HybridV1','HybridP3'])&(C('expert')!='Core')).select('model',C('id').str.slice(2).cast(pl.Int64),C('side','uid').cast(pl.Int64))
 original=pl.scan_csv(X/'cache/timeline_audit.csv',infer_schema_length=15000,schema_overrides={'open_ids':pl.String},null_values=['NaN']).filter(C('policy').is_in(['Flexible','B'])&(C('test')=='base')).collect()
 original.write_parquet(O/'original_admissions.parquet')
 for m in ['HybridV1','HybridP3']:
  p=source.filter(C('model')==m).join(original.filter((C('model')==m)&(C('policy')=='Flexible')),on=['uid','model'])
  a=a.join(p.select('id','side',*[C(k).alias(m+'_'+k) for k in ['uid','lots','reason','risk','net']]),on=['id','side'],how='left',validate='1:1')
 a=a.join(read(O/'noise_stability.csv').rename({'j':'sym'}).select('sym','side','q50','q70','q85'),on=['sym','side'])
 a=a.with_columns((C('sl')-C('entry')).abs().alias('sl_distance'),(C('tp')-C('entry')).abs().alias('tp_distance'),(C('ask')-C('bid')).alias('spread'),pl.when(C('sym')==0).then(9).otherwise(2).alias('commission_ticks'),C('entry').alias('request_price_ticks'),pl.when(C('entry').is_not_null()).then(0).alias('slippage'),pl.when(C('reason')==1).then(C('end_ms')-C('fill_ms')).alias('time_to_sl'),pl.when(C('reason')==2).then(C('end_ms')-C('fill_ms')).alias('time_to_tp'),pl.when(C('fold')==0).then(pl.lit('P0_MayJun')).otherwise(pl.lit('P1_JulAug')).alias('package'))
 a=a.with_columns((C('sl_distance')/C('atr')<=C('q50')).alias('noise50'),(C('sl_distance')/C('atr')<=C('q70')).alias('noise70'),(C('sl_distance')/C('atr')<=C('q85')).alias('noise85'),(C('side')==-C('structure5')).alias('against5'),(C('mae15')>=C('sl_distance')/C('atr')).alias('crossed15'))
 a.write_csv(O/'original_geometry_audit.csv')
 s=a.filter(C('proposal'))
 print('original',a.height,s.height,'valid',s['entry'].count())
 print('noise stats',s.select(C('noise50','noise70','noise85','crossed15').sum()).rows())
 p=table('post')
 p.write_csv(O/'post_stop_windows.csv')
 print('recoveries',p.group_by('window').agg((C('target_ms')>0).sum(),(C('breakeven_ms')>0).sum(),C('complete').sum(),pl.len()).sort('window').rows())
 s.group_by('symbol','side','structure5').agg(pl.len(),C('entry').count(),C('noise50','crossed15').mean(),C('net_r').mean()).write_csv(O/'structure_diagnostics.csv')
 s.join(a.select('id',(-C('side')).alias('side'),C('net_r').alias('flip'),C('entry').alias('flip_entry')),on=['id','side']).with_columns(pl.when(C('ctx_trend5')*C('side')>0).then(C('net_r')).when(C('ctx_trend5')*C('side')<0).then(C('flip')).otherwise(0.).alias('trend_R'),pl.lit(0.).alias('abstain')).write_parquet(W/'control.parquet')
 stat('original')
def compare():
 room()
 a=pl.read_parquet(O/'trajectory_results.parquet').filter(C('proposal'))
 z=pl.read_parquet(W/'control.parquet').select('id','structure5','ctx_trend5','flip','sl_distance','commission_ticks','abstain').with_columns((C('flip')*C('sl_distance')/(C('sl_distance')+C('commission_ticks')+1)).alias('flip'))
 b=a.filter(C('geometry_id')=='G0_T0').select('uid','ttl',C('net_pnl').alias('base'),C('net_r').alias('base_R'),C('exit_reason').alias('original'),C('holding_seconds').alias('duration0'),C('valid').alias('ok0'),C('volume').alias('q0'))
 p=read(O/'post_stop_none.csv').filter(C('window')==120).select('id','target_ms',C('complete').cast(pl.Int64))
 x=a.join(b,on=['uid','ttl']).join(p,on='id',how='left').join(z,on='id')
 x=x.with_columns((C('net_pnl')-C('base')).alias('delta'),(C('net_r')-C('base_R')).alias('delta_R'),(C('side')*C('ctx_trend5')<0).alias('against_trend'))
 both=x.filter(C('valid')&C('ok0')).with_columns(pl.when(C('side')*C('ctx_trend5')<0).then(C('flip')).when(C('side')*C('ctx_trend5')>0).then(C('base_R')).otherwise(0.).alias('trend_R'))
 both.write_parquet(W/'paired.parquet')
 cols=['geometry_id','ttl']
 summary=both.group_by(cols).agg(pl.len(),C('native').sum(),C('delta_R','net_r','holding_seconds').mean(),C('delta','net_pnl','initial_risk_usd','base','costs').sum(),
  ((C('original')==1)&(C('net_pnl')>0)).sum().alias('converted_SL'),((C('original')==1)&(C('net_pnl')<0)&(C('holding_seconds')>C('duration0'))).sum().alias('delayed_SL'),
  ((C('base')>0)&(C('net_pnl')<0)).sum().alias('win_to_loss'),((C('base')>0)&(C('net_pnl')>0)&(C('delta')<0)&(C('volume')<C('q0'))).sum().alias('smaller_wins'),
  ((C('original')==1)&C('target_ms').is_not_null()&(C('net_pnl')>0)).sum().alias('recoverable_also_TP120'),
  ((C('base')>0)&(C('delta')<0)).sum().alias('hurt'),(C('exit_reason')==2).sum().alias('tp_hits'))
 summary=summary.join(x.group_by(cols).agg((C('volume')==0).sum().alias('unpriced_or_minimum'),((C('volume')==0)&(C('entry_timestamp')>0)&C('native')).sum().alias('min_lot'),C('censored').sum()),on=cols).sort('ttl','geometry_id')
 summary.write_csv(O/'target_comparison.csv')
 both.filter(C('ttl')==60).group_by('geometry_id','against_trend','side').agg(pl.len(),C('net_r','base_R','trend_R','flip','abstain','delta_R').mean(),((C('base')<0)&(C('net_pnl')<0)&(C('flip')>0)).sum().alias('directional_pattern')).write_csv(O/'direction_vs_geometry.csv')
 x.filter(C('original')==1).select('id','uid','geometry_id','ttl','availability','side','duration0','holding_seconds','base','net_pnl','volume','exit_reason','target_ms','complete','censored').write_csv(O/'premature_stop_analysis.csv')
 both.filter(C('ttl')==0).group_by('geometry_id','symbol','side','structure5').agg(pl.len(),C('delta_R','net_r').mean(),C('delta').sum()).write_csv(O/'subgroups.csv')
 print('diag',summary.filter((C('ttl')==0)&C('geometry_id').is_in(['G0_T0','G1c_T0','G2_T0','G3_T0'])).select('geometry_id','len','native','converted_SL','win_to_loss','hurt','censored').rows())
 stat('diagnostic')
if __name__=='__main__':audit() if len(sys.argv)==1 else compare()
