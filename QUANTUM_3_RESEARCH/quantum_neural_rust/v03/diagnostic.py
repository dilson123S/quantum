import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
def run():
 room()
 ref=pd.read_csv(R/'reference.csv')
 history=pd.read_csv(R/'window_stats.csv').merge(ref[['fold','sym','model','side','baseline']],on=['fold','sym','model','side'],validate='m:1')
 history['vs_train']=history['mean']-history.baseline;csv('competence_history',history)
 shift=pd.read_csv(R/'distribution_shift.csv').groupby(['model','fold','sym','day_i'])[['z_abs','psi','cusum']].mean().reset_index()
 cal=pd.read_csv(R/'calibration_drift.csv')
 # The outcome of the following scheduled day, including abstention as zero utility.
 lab=pd.read_parquet(R/'matured_experiences.parquet',columns=[oid,'model','side','realized','paired_ms'])
 p=pd.read_parquet(R/'expert_predictions.parquet',columns=[oid,'request','sym','day_i','model','fold','side','selected','prediction','prior_bias'])
 lab=lab[lab.model!='Core']
 p=p[p.model!='Core'].merge(lab,on=[oid,'model','side'],validate='1:1')
 p['error']=p.realized-p.prediction;p['abs_error']=abs(p.error);p['mae_adjusted']=abs(p.error-p.prior_bias)
 p['value']=np.where(p.selected,p.realized,0.)
 shift['next']=shift.groupby(['model','fold','sym']).day_i.shift(-1)
 by=p[p.paired_ms.notna()].groupby(['model','fold','sym','day_i']).agg(mae=('abs_error','mean'),value=('value','sum'),n=(oid,'size'),proposals=('selected','sum')).reset_index()
 by['utility']=by.value*2/by.n
 a=shift.merge(by.rename(columns={'day_i':'next'}),on=['model','fold','sym','next'])
 tests=[]
 for (m,f),g in a.groupby(['model','fold']):
  for metric in ['psi','z_abs','cusum']:
   # Center ranks by instrument, use common UTC days, never treat forecast rows as independent.
   u=g.groupby('sym')[[metric,'mae','utility']].rank(pct=True).groupby(g.next).mean()
   tests.append(dict(model=m,fold=f,indicator=metric,n_days=len(u),rho_error=u[metric].corr(u.mae),rho_economic=u[metric].corr(u.utility)))
 csv('shift_association',tests)
 perf=[]
 for (m,f),g in p.groupby(['model','fold']):
  for label,w in [('all',g),('proposals',g[g.selected])]:
   perf.append(dict(model=m,fold=f,subset=label,n=len(w),days=w.day_i.nunique(),mean_pred=w.prediction.mean(),net_r=w.realized.mean(),bias=w.error.mean(),mae=w.abs_error.mean(),mae_after=w.mae_adjusted.mean(),corr=w.prediction.corr(w.realized)))
 csv('prediction_quality',perf)
 test=history[history.state=='descriptive'].copy()
 test['next']=test.merge(shift[["model","fold","sym","day_i","next"]],on=['model','fold','sym','day_i'],how='left')['next'].values
 c=test.merge(cal.rename(columns={'day_i':'next'}),on=['model','fold','sym','side','next'],suffixes=['','_next'])
 r=[]
 for (k,m,f),g in c.groupby(['window','model','fold']):
  z=g.groupby('next')[['mean','mean_next','bias','bias_next']].mean()
  r.append(dict(window=k,model=m,fold=f,days=len(z),mean_corr=z['mean'].corr(z.mean_next),bias_corr=z.bias.corr(z.bias_next)))
 csv('memory_association',r)
 sel=pd.read_csv(R/'expert_selection.csv')
 sel['changed']=sel.P3!=sel.P0
 csv('switches',sel.groupby(['fold','status','expert']).agg(events=(oid,'size'),action_change=('changed','sum')).reset_index())
 csv('action_changes',[dict(policy=k,fold=f,changed=sum(u[k]!=u.P0),triggered=sum(u[k]!=0),skips=sum((u.P0!=0)&(u[k]==0)),new=sum((u.P0==0)&(u[k]!=0))) for k in ['P1','P2','P3'] for f,u in sel.groupby('fold')])
 # No implicit EV for Core. Its own brackets cannot be compared as V1 labels.
 core=pd.read_parquet(R/'matured_experiences.parquet',filters=[('model','=','Core')])
 csv('core_diagnostics',core.groupby(['fold','symbol','side']).agg(events=('request','size'),days=('day_i','nunique'),measured_r=('realized','mean'),mean_cost=('execution_cost','mean'),last=('mature_ms','max')).reset_index())
if __name__=='__main__':run()
