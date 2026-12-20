from common import *
import numpy as np,pandas as pd
def stress(t):
 rows=[]
 for (s,k,a),x in t.groupby(['instrument','strategy','arm']):
  for p in ('A','B','S','AB'):
   v=x[x.period.isin(list(p))&x.complete]
   groups={f:v[v.scenario==f].set_index('opportunity_id') for f in ('base','fixed','full')}
   b=groups['base']
   for mode in ('fixed','full'):
    m=groups[mode]
    idx=b.index.intersection(m.index)
    both=m.loc[idx];original=b.loc[idx]
    if mode=='fixed':
     for field in ['stop_loss','take_profit','expiry','denominator','side']:
      require((both[field]==original[field]).all(),'estrés '+field)
    delta=both.net_r-original.net_r
    require(abs(delta.sum()-((both.gross_r-original.gross_r)-(both.spread_r-original.spread_r)-(both.slippage_r-original.slippage_r)-(both.limit_r-original.limit_r)-(both.fee_r-original.fee_r)).sum())<1e-7,'estrés neto')
    rows.append(dict(instrument=s,strategy=k,arm=a,period=p,scenario=mode,n_base=len(b),n_adverse=len(m),paired=len(idx),share=len(idx)/len(b) if len(b) else 0,
       base_r=b.net_r.sum(),comparable_base_r=original.net_r.sum(),adverse_pair_r=both.net_r.sum(),delta_paired_r=delta.sum(),adverse_total_r=m.net_r.sum(),
       lost=len(b)-len(idx),new=len(m)-len(idx),lost_base_r=b.loc[b.index.difference(idx),'net_r'].sum(),new_adverse_r=m.loc[m.index.difference(idx),'net_r'].sum(),
       delta_entry_ticks=(both.side*(both.entry-original.entry)).mean(),delta_risk_ticks=(both.stop_distance-original.stop_distance).mean(),modified_tp=(both.take_profit!=original.take_profit).sum(),
       **{'delta_'+f:(both[f]-original[f]).sum() for f in ['gross_r','spread_r','fee_r','limit_r','slippage_r']}))
 a=pd.DataFrame(rows);a.to_csv(OUT/'stress_results.csv',index=False)
 return a
def classify(eco,stats,shock):
 res=[]
 for s in I:
  for k,arms in ARMS.items():
   def sub(d):return d[(d.instrument==s)&(d.strategy==k)]
   x=sub(eco);stat=sub(stats);b=x[(x.arm=='base')&(x.scenario=='base')].set_index('period')
   a,y,total=[b.loc[p] for p in ('A','B','AB')]
   e=sub(shock);e=e[(e.arm=='base')&(e.period=='AB')].set_index('scenario')
   fix=e.loc['fixed'];full=e.loc['full']
   h=stat[stat.arm=='base'].iloc[0]
   dif=stat[stat.comparison=='base_minus_control_R_week']
   reasons=[]
   enough=min(a.n,y.n)>=20 and total.weeks>=10 and total.coverage>=.95
   if not enough:reasons.append('muestra o cobertura insuficiente')
   if a.net_r<0 and y.net_r<0:reasons.append('negativa en A y B')
   elif min(a.net_r,y.net_r)<=0:reasons.append('sin persistencia A/B')
   if total.ex_best_week<=0:reasons.append('sin margen al excluir la mejor semana')
   if not (h.low>0 and h.holm<.05):reasons.append('sin respaldo estadístico corregido')
   if not ((dif.estimate>0)&(dif.holm<.05)).all():reasons.append('no supera todos los controles')
   if fix.share<.95:reasons.append('menos del 95% pareado en estrés')
   if fix.adverse_pair_r<=0 or full.adverse_total_r<=0:reasons.append('estrés negativo o sin evidencia')
   if not I[s]['fee_verified']:reasons.append('tarifa estimada')
   status='RECHAZADA' if enough and a.net_r<0 and y.net_r<0 else 'INCONCLUSA' if reasons else 'PROMETEDORA'
   res.append(dict(instrument=s,strategy=k,classification=status,n_a=a.n,n_b=y.n,a_r=a.net_r,b_r=y.net_r,sep_r=b.loc['S'].net_r,base_r=total.net_r,mean=total.expectancy,
    pf=total.pf,closed_dd=total.dd_closed,float_dd=total.dd_float,net_ex_best=total.ex_best_week,positive_controls=int((dif.estimate>0).sum()),controls=len(dif),
    holm=h.holm,low=h.low,high=h.high,fixed_orig=fix.comparable_base_r,fixed_r=fix.adverse_pair_r,full_r=full.adverse_total_r,criteria=' | '.join(reasons)))
 z=pd.DataFrame(res);z.to_csv(OUT/'classification.csv',index=False)
 return z
