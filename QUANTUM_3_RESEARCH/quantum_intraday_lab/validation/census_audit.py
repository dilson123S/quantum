"""Comprobación de la población y los intervalos. No calcula pagos."""
from common import *
import pandas as pd,numpy as np
from data.session_calendar import trading,period,schedule
def verify():
 lock=read(OUT/'census_lock.json')
 require(hashfile('preregistro.json')==lock['plan'],'protocolo')
 for f,h in lock['files'].items():require(hashfile(OUT/f)==h,f)
 x=pd.read_csv(OUT/'opportunities.csv',usecols=['strategy','instrument','arm','timestamp','setup','state','period','opportunity_id','census','day','reason'],keep_default_na=False)
 f=pd.read_csv(OUT/'frequency.csv')
 f=f[f.period=='AB']
 require(len(f)==12 and x.opportunity_id.is_unique,'universo')
 require(not x.timestamp.lt(x.setup).any(),'anticipación')
 require((f.setups==f.triggered+f.cancelled).all(),'contabilidad')
 require((f.triggered==f[['cost','rr','geometry','contract','session','no_quote','potential']].sum(axis=1)).all(),'motivos')
 require(len(x[x.state=='ENTRY_REQUESTED'])==sum(v['truncated']+v['paired_checks'] for v in read(OUT/'causality.json')),'truncamiento')
 cols=['strategy','instrument','period','arm']
 counts=x.groupby(cols).size().rename('setups').to_frame()
 for name,mask in [('requests',x.state=='ENTRY_REQUESTED'),('admitted',x.census=='eligible'),('unmatched',x.reason=='unmatched')]:
  counts[name]=x[mask].groupby(cols).size()
 counts.fillna(0).astype(int).to_csv(OUT/'census_controls.csv')
 for s in I:
  for k in ARMS:
   z=x[(x.strategy==k)&(x.instrument==s)]
   require(set(z.arm)==set(ARMS[k]),('brazos',s,k))
   for arm in ['opposite','random']:
    require((z.arm==arm).sum()==((z.arm=='base') & z.state.eq('ENTRY_REQUESTED')).sum(),('control',arm,s,k))
 daily=pd.read_csv(OUT/'frequency_days.csv')
 require(len(daily)==len(trading())*12,'calendario')
 print(f[['instrument','strategy','setups','triggered','cost','geometry','rr','contract','potential','days_zero']].to_string(index=False))
 print('A+B antes de ocupación',f.potential.sum(),f.potential.sum()/int(f.days.iloc[0]))
 print('Sin pareja',sum(x.reason=='unmatched'))
def sessions():
 x=pd.read_csv(OUT/'data_quality.csv')
 require(x.hash_ok.all() and not x.invalid.sum() and x.shape[0]==1460,'archivos')
 x['month']=x.day.str[:7]
 x['utc_halt']=x.halt_ny.str[11:16]
 v=x[x.eligible_day].groupby(['instrument','month','utc_halt'],as_index=False).agg(days=('day','size'),days_data=('ticks_eligible',lambda a:(a>0).sum()),ticks=('ticks_eligible','sum'),gaps_left=('gaps_active','sum'),pause_ticks=('ticks_in_nominal_pause','sum'),complete_M5=('complete_5','sum'),observed_M5=('observed_5','sum'))
 v.to_csv(OUT/'sessions.csv',index=False)
 require((v.days==v.days_data).all(),'sin datos')
 print('Sesiones hábiles',len(trading()),'huecos >60s',v.gaps_left.sum(),'días festivos excluidos',len(x[x.holiday & (x.period!='warm')])//4)
