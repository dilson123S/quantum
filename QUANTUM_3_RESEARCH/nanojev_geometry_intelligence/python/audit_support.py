import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
C=pl.col
from statistical_validation import blocks
room()
q=pl.read_parquet(W/'paired.parquet').filter(C('ttl')==0)
r=pl.read_parquet(O/'geometry_candidates.parquet')
wide=r.filter((C('unclipped_atr')>3)&C('geometry_id').is_in(['G2_T0','G3_T0'])).join(q.filter(C('geometry_id')=='G0_T0').select('uid','symbol','net_r','exit_reason'),on='uid',suffix='_base')
wide.group_by('symbol','geometry_id').agg(pl.len(),C('unclipped_atr').median(),C('net_r').mean(),(C('exit_reason')==1).sum().alias('SL')).sort('geometry_id','symbol').write_csv(O/'beyond_3atr_V1.csv')
v=q.filter(C('geometry_id')=='G0_T0').join(read(O/'volatility_noise.csv').select('id','adverse_sell'),on='id')
v.group_by('symbol').agg(pl.len(),(C('adverse_sell')>=C('distance_ticks')).sum().alias('prior_5'),C('net_r').mean(),(C('exit_reason')==1).sum().alias('SL')).sort('symbol').write_csv(O/'noise_before.csv')
rows=[]
for g in ['G1a_T0','G1b_T0','G1c_T0','G2_T0','G3_T0','G4_T0']:
 for h in ['G0_T0','G1b_T0']:
  if g==h:continue
  pair=q.filter((C('geometry_id')==g)&C('native')).join(q.filter((C('geometry_id')==h)&C('native')).select('uid','net_r','net_pnl'),on='uid',suffix='_ref')
  d=pair.with_columns((C('net_r')-C('net_r_ref')).alias('effect'))
  for tag,u in [('all',d),('July',d.filter(C('day')<20666)),('Aug',d.filter(C('day')>=20666))]:
   rows.append(dict(candidate=g,reference=h,period=tag,n=len(u),mean_delta_R=u['effect'].mean(),matched_usd_per_id=float((u['net_pnl']-u['net_pnl_ref']).mean()),positive=(u['effect']>0).sum(),negative=(u['effect']<0).sum()))
pl.DataFrame(rows).write_csv(O/'support_matched.csv')
print([x for x in rows if x['candidate']=='G2_T0' and x['reference']=='G1b_T0'])
z=pl.read_parquet(O/'trajectory_results.parquet').filter(C('proposal')&(C('ttl')==0))
z.group_by('geometry_id','availability').agg(pl.len(),C('valid').sum(),C('censored').sum()).sort('geometry_id','availability').write_csv(O/'availability.csv')
d=pl.read_parquet(O/'daily.parquet').filter((C('model')=='HybridV1')&(C('test')=='G0_T0-0')&(C('policy')=='Flexible')&C('dd_locked')).sort('day_i')
print('DD',dt.datetime.fromtimestamp(d['dd_at'][0]/1000,dt.UTC))
p=read(O/'portfolio_comparison.csv');a=read(O/'statistical_results.csv')
assert p.height==568
assert a.filter((C('day_holm')<.05)&(C('week_holm')<.05)&(C('delta')>0)).height==0
assert not load(O/'gate.json')['authorise_head']
hold={"version":1,"status":"archived_no_new_followup","mode":"research_only","allow_orders":False,"connected":False,"auto_start":False,"policies_frozen":True,"base_books":[{"label":"G0_T0","horizon":"TIME60"},{"label":"G0_T0","horizon":"NONE"}],"event_keys":["package_hash","symbol","decision_utc_ms","side","sealed_ms","source_hash"],"require_sealed_before_result":True,"replay_missed":False,"fixed":None,"structural":None,"neural_selector":None,"new_forward_trades":0,"reason":"Sin evidencia externa independiente. Referencias declarativas. No modificar libros de producción."}
dump(O/'prospective_books.json',hold)
d=read(O/'portfolio_comparison.csv').filter(C('config')!='replica').join(read(O/'frequency_comparison.csv'),on=['model','profile','config'])
assert not d.filter(C('peak_open')>pl.when(C('profile')=='B').then(4).otherwise(2)).height
print('Counts',len(p),len(a))
stat('support')
