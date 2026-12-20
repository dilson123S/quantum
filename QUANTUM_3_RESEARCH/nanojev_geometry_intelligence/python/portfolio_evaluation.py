import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
from generate_geometries import table
C=pl.col
def save(records,name):pl.DataFrame(records,infer_schema_length=None).write_csv(O/(name+'.csv'))
def calc():
 room();stat('portfolio')
 s=pl.read_parquet(W/'signals.parquet')
 src=table('path').join(s.select('id','uid','proposal','atr','symbol','fold','P3','expert','v1','buffer','level5','level15','opposite'),on='uid',validate='m:1')
 assert src.height==1724*31*3
 src=src.with_columns(C('id').alias('opportunity_id'),C('entry_timestamp').alias('fill_ms'),((C('entry_price')-C('stop_price')).abs()).alias('distance_ticks'),
  ((C('entry_price')-C('target_price')).abs()).alias('tp_ticks'),(C('request')//D).alias('day'),(C('exit_reason')==1).alias('stop'),(C('exit_reason')==2).alias('target'))
 src=src.with_columns((C('distance_ticks')/C('atr')).alias('distance_atr'),(C('distance_ticks')/100).alias('distance_points'),(100*C('distance_ticks')/C('entry_price')).alias('distance_pct'),
   (C('availability')=='ok').alias('native'),(C('net_pnl').is_finite()&(C('volume')>0)&~C('censored')).alias('valid'))
 src.write_parquet(O/'trajectory_results.parquet')
 z=src.filter(C('ttl')==60)
 # Keep requested prices of rejected levels apart from the G0 fallback used by the books.
 rows=[]
 for r in z.select('uid','id','geometry_id','entry_price','atr','availability','level5','level15','buffer','opposite','distance_atr','stop_price','target_price','request','side','native','initial_risk_usd','loss_per_lot','distance_points','distance_pct','distance_ticks','volume','tp_ticks').iter_rows(named=True):
  family,target,*b=r['geometry_id'].split('_')
  if family in ('G2','G3','G4'):
   lev=r['level15' if family=='G3' else 'level5'];r['raw_level']=lev
   width={'zero':0.,'ten':.1*r['atr'],'quarter':.25*r['atr']}.get(b[0] if b else '-',r['buffer']);r['buffer_used']=width
   if lev is not None and r['entry_price']>0:
    sd=r['side'];dist=sd*r['entry_price']-math.floor(sd*lev-width)
    r['unclipped_atr']=max(dist,math.floor(r['atr']+.5) if family=='G4' else dist)/r['atr']
  r['candidate_sl']=r['stop_price'] if r['native'] else None;r['candidate_tp']=r['target_price'] if r['native'] else None
  rows.append(r)
 g=pl.DataFrame(rows,infer_schema_length=None);g.write_parquet(O/'geometry_candidates.parquet')
 g.filter(C('unclipped_atr')>3).group_by('geometry_id').agg(pl.len(),C('unclipped_atr').median()).write_csv(O/'outside_3atr.csv')
 g.select('id','uid','geometry_id','availability','entry_price','candidate_sl','candidate_tp','loss_per_lot','volume','initial_risk_usd','distance_atr','distance_ticks','distance_pct').write_csv(O/'position_sizing.csv')
 for fam in ('G2','G3','G4'):
  assert g.filter((C('request')<1785542400000)&(C('geometry_id')==fam+'_T0')&C('native')).height>=50
 # Preserve economic admissions for all controls. Never count a fallback as an available alternative.
 a=pl.scan_csv(W/'audit.csv',infer_schema_length=15000,null_values=['NaN','nan'],schema_overrides={'open_ids':pl.String}).collect()
 a.write_parquet(O/'ledger.parquet')
 days=table('days');days.write_parquet(O/'daily.parquet')
 if a['net'].is_nan().any():raise RuntimeError('NaN')
 # exact control versus external legacy book
 old=pl.scan_csv(X/'cache/timeline_audit.csv',infer_schema_length=10000,null_values=['NaN'],schema_overrides={'open_ids':pl.String}).filter(C('model').is_in(['HybridV1','V1','Core','HybridP3'])&C('policy').is_in(['Flexible','B'])&(C('test')=='base')).collect()
 keys=['uid','model','policy'];rep=a.filter(C('test')=='replica')
 y=rep.join(old,on=keys,suffix='_old',validate='1:1')
 cols=['reason','lots','net','risk','fill_ms','fill_ticks','closed_ms','close_ticks']
 valid=[C(k).eq_missing(C(k+'_old')) for k in cols]
 dif=y.filter(~pl.all_horizontal(valid));dif.write_csv(O/'portfolio_divergences.csv')
 print('Parity',len(old),len(rep),len(y),len(dif),flush=True)
 assert len(y)==len(old)==len(rep) and not len(dif)
 accepted=a.filter(C('reason')=='accepted')
 assert not accepted.filter((C('risk')>C('available')+1e-6)|(C('risk')>C('requested')+1e-6)).height
 assert not accepted.group_by('test','policy','model','uid').len().filter(C('len')>1).height
 proposal=s.select('uid','symbol','request','side')
 # Cash attribution is by original uid and closing day, retaining censored positions separately.
 ledger=accepted.join(proposal,on='uid',how='left').with_columns((C('net')/C('risk')).alias('retR'),((C('closed_ms')-C('fill_ms'))/60000).alias('mins'))
 perf=[];freq=[];attrib=[];risk=[];cash=[]
 aggs=days.group_by('model','policy','test').agg(C('cash').sort_by('day_i').last().alias('last_cash'),C('dd_usd').max(),C('dd_pct').max(),C('used').max() if 'used' in days.columns else C('nominal').max(),C('margin').max(),C('min_free').min(),C('positions').max(),C('us').max(),C('dd_locked').any(),C('day_locked').sum(),C('unresolved').sort_by('day_i').last())
 ag={tuple(r[x] for x in ('model','policy','test')):r for r in aggs.to_dicts()}
 log=ledger.partition_by(['model','policy','test'],as_dict=True)
 paths={(x['uid'],x['geometry_id']+'-'+str(x['ttl'])):x['fin_ticks']*(1 if x['j']==0 else .01) for x in src.select('uid','geometry_id','ttl','fin_ticks','j').iter_rows(named=True)}
 sessions=list(map(int,(X/'cache/days.txt').read_text().split()))
 for ix,(key,x) in enumerate(log.items()):
  if ix%90==0:room()
  m,p,t=key;base='G0_T0-'+t.split('-')[-1] if t!='replica' else t
  i=dict(model=m,profile=p,config=t)
  b=log[m,p,base];r=ag[key]
  live=x.filter(C('net').is_not_null());n=live.height;profits=live['net'].to_numpy();total=profits.sum()
  assert abs(total+10000-r['last_cash'])<1e-6,(i,total,r)
  tail=profits[profits<0].sum()
  perf.append(dict(**i,n=x.height,closed=n,unresolved=x.height-n,net=total,net_per_close=total/n if n else None,mean_R=live['retR'].mean(),net_per_risk=total/live['risk'].sum() if n else None,PF=profits[profits>0].sum()/(-tail) if tail else None,wins=int((profits>0).sum()),losses=int((profits<0).sum()),risk=x['risk'].sum(),cost=live['cost'].sum(),fin=sum(paths.get((v,t),0)*q for v,q in live.select('uid','lots').rows()),dd_pct=r['dd_pct']*100,margin=r['margin'],peak_open=r['positions'],slots_risk=r['nominal'],stopped=r['dd_locked'],duration_min=live['mins'].mean(),frequency=x.height/84,august=live.filter(C('day_i')>=20666)['net'].sum()))
  risk.append(r)
  counts=np.array([int((x['day_i']==k).sum()) for k in sessions])
  freq.append(dict(**i,sessions=len(counts),mean=counts.mean(),median=np.median(counts),zero=int((counts==0).sum()),p95=np.percentile(counts,95),max=int(counts.max()),calendar=x.height/123))
  if t=='replica':continue
  a1={z['uid']:z for z in live.iter_rows(named=True)}
  b1={z['uid']:z for z in b.filter(C('net').is_not_null()).iter_rows(named=True)}
  common=set(a1)&set(b1);extra=set(a1)-set(b1);gone=set(b1)-set(a1)
  delta=total-sum(v['net'] for v in b1.values())
  size=gross=cost=fin=0.;conv=harm=less=prolong=0;groups=[0.]*4
  for u in common:
   aa=a1[u];bb=b1[u];v=aa['net'];w=bb['net']
   size+=(aa['lots']-bb['lots'])*w/bb['lots']
   scale=aa['lots']/bb['lots']
   f=(paths.get((u,t),0)-paths.get((u,base),0))*aa['lots']
   gross+=(v+aa['cost'])-(w+bb['cost'])*scale
   cost+=bb['cost']*scale-aa['cost']+f;fin-=f
   cat=0 if w<0<v else 1 if w>0>v else 2 if w<=0 else 3
   groups[cat]+=v-w;conv+=int(cat==0);harm+=int(cat==1)
   less+=int(v>0 and v<w and aa['lots']<bb['lots']);prolong+=int(v<0 and w<0 and aa['mins']>bb['mins'])
  add=sum(a1[u]['net'] for u in extra);lost=-sum(b1[u]['net'] for u in gone)
  residual=delta-(size+gross+fin+cost+add+lost)
  assert abs(residual)<1e-6
  attrib.append(dict(**i,delta=delta,converted=conv,damaged=harm,reduced_size_winners=less,prolonged_losses=prolong,converted_usd=groups[0],damaged_usd=groups[1],loss_delta=groups[2],win_delta=groups[3],size=size,price=gross,cost_delta=cost,finance_delta=fin,additional=len(extra),additional_usd=add,displaced=len(gone),displaced_effect=lost,dd_suspended=r['dd_locked'],residual=residual))
  xday={}
  for mapping,sig in [(a1,1),(b1,-1)]:
   for z in mapping.values():
    dd=int(z['closed_ms'])//D
    xday[dd]=xday.get(dd,0.)+sig*z['net']
  cash.extend(dict(**i,day=k,delta=v) for k,v in xday.items())
 save(perf,'portfolio_comparison');save(risk,'floating_drawdown');save(freq,'frequency_comparison');save(attrib,'economic_attribution')
 pl.DataFrame(cash).write_parquet(W/'cash.parquet')
 a.group_by('model','policy','test','reason','binding').len().write_csv(O/'rejections.csv')
 stat('portfolio:end')
if __name__=='__main__':calc()
