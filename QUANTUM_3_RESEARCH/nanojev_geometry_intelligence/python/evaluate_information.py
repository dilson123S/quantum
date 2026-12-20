import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
from calibration import fits,errors
from sklearn.linear_model import Ridge,LogisticRegression
from sklearn.tree import DecisionTreeRegressor
from sklearn.preprocessing import StandardScaler
import pandas as pd
C=pl.col
def run():
 room();stat('info')
 # Primary label follows actual policy. Emit one independent gate per simple method.
 z=pl.read_parquet(W/'paired.parquet').filter((C('ttl')==0)&C('native')&(C('geometry_id')!='G0_T0'))
 a=pl.read_parquet(W/'eval.parquet').filter(C('side')!=0).rename({'observation_id':'id'})
 k=pl.read_parquet(O/'structural_context.parquet').filter((C('timeframe')==5)&(C('radius')==2))
 a=a.join(k.select('id','trend','break_up','break_down','recovered','retest','expansion','compression'),on='id').join(table_signals(),on='id')
 emb=np.load(R/'embeddings1.npz')
 assert len(set(emb['index']))==len(emb['index'])
 ix={v:n for n,v in enumerate(emb['index'])}
 vector=emb['values'][[ix[i] for i in a['seq']]].astype(float)
 assert np.isfinite(vector).all()
 feats=a.select('buy','sell','side','atr','ctx_cost','ctx_er5','ctx_position5','ctx_vol5','ctx_trend5','ctx_momentum','ctx_ny','ctx_asia','ctx_usa','trend','break_up','break_down','recovered','retest','expansion','compression',*[f'ctx_asset{i}' for i in range(4)],*[(C(c)-C('close0'))/C('atr') for c in ['level5','level15','opposite']]).to_numpy().astype(float)
 pos={i:x for x,i in enumerate(a['id'])}
 ref=pl.read_parquet(O/'trajectory_results.parquet').filter((C('geometry_id')=='G0_T0')&(C('ttl')==0)&C('proposal')).select('uid',C('exit_timestamp').alias('base_end'))
 df=z.join(ref,on='uid').to_pandas().reset_index(drop=True)
 df['end']=df[['exit_timestamp','base_end']].max(axis=1)
 limit1=1784592000000;limit2=1785542400000
 full=df.groupby('uid').size()
 df['h']=df.request//3600000
 budget=df.drop_duplicates('uid').groupby('h').size()
 df['weight']=1/(df.uid.map(full)*df.h.map(budget))
 scores=[];dec=[];calibration=[]
 for gi,(g,r) in enumerate(df.groupby('geometry_id')):
  if gi%5==0:room()
  r=r.sort_values('request')
  train=(r.request<limit1)&(r.end<limit1-D);cal=(r.request>=limit1)&(r.request<limit2)&(r.end<limit2-D);test=r.request>=limit2
  if train.sum()<30 or cal.sum()<10 or test.sum()<10:
   scores.append(dict(geometry=g,method='insufficient',train=int(train.sum()),cal=int(cal.sum()),test=int(test.sum())))
   continue
  j=np.array([pos[i] for i in r.id])
  y=r.delta_R.to_numpy();w=r.weight.to_numpy();u=w[train];u=u/u.mean()
  X=feats[j];valid=np.isfinite(X)
  # Fixed neutral placeholder with explicit availability flags for absent levels.
  X=np.column_stack((np.where(valid,X,0),valid.astype(float)))
  sc=StandardScaler().fit(X[train],sample_weight=u);X=sc.transform(X)
  neural=StandardScaler().fit(vector[j][train],sample_weight=u).transform(vector[j])
  base=np.average(y[train],weights=u)
  raw={'constant':np.full(len(r),base),'ridge':Ridge(alpha=10).fit(X[train],y[train],sample_weight=u).predict(X),
       'tree3':DecisionTreeRegressor(max_depth=3,min_samples_leaf=30,random_state=4711).fit(X[train],y[train],sample_weight=u).predict(X),
       'encoder_ridge':Ridge(alpha=10).fit(neural[train],y[train],sample_weight=u).predict(neural)}
  label=y[train]>0
  if label.any() and not label.all():
   pr=LogisticRegression(C=1.,max_iter=500).fit(X[train],label,sample_weight=u).predict_proba(X)[:,1]
   raw['logit']=pr*np.average(y[train][label],weights=u[label])+(1-pr)*np.average(y[train][~label],weights=u[~label])
  else:raw['logit']=raw['constant']
  for method,p in raw.items():
   for c,inter,slope in fits(p[cal],y[cal],w[cal]):
    forecast=inter+p*slope
    # avoid making any choice from outcomes in the evaluation period
    poscal=cal&(p>0);allowed=bool(poscal.sum()>=10 and np.average(y[poscal],weights=w[poscal])>0)
    calibration.append(dict(geometry=g,method=method,calibration=c,intercept=inter,slope=slope,positive=int((forecast[test]>0).sum()),eligible=allowed,**errors(forecast[test],y[test])))
    if c!='regularized':continue
    scores.append(dict(geometry=g,method=method,train=int(train.sum()),cal=int(cal.sum()),test=int(test.sum()),n_blocks=int(r[test].h.nunique()),cal_mean=base,eval_deltaR=y[test].mean(),**errors(p[test],y[test])))
    for i in np.flatnonzero(test):
     rr=r.iloc[i]
     dec.append((int(rr.uid),int(rr.request),g,method,allowed,float(p[i]),float(forecast[i]),float(y[i]),float(rr.delta)))
 df=pd.DataFrame(dec,columns=['uid','request','geometry','method','allowed','raw','forecast','delta_R','delta_USD'])
 df.to_parquet(O/'simple_predictions.parquet',index=False)
 pd.DataFrame(calibration).to_csv(O/'simple_calibration.csv',index=False)
 pd.DataFrame(scores).to_csv(O/'geometry_information_value.csv',index=False)
 test=a.filter(C('request')>=limit2).select('id','request').join(table_signals_uid(),on='id').to_pandas()
 # P1 must choose from available geometry masks; no outcome-based selection of labels.
 # If any unresolved action could change ranking, withhold that opportunity from paired comparison.
 candidates=pl.read_parquet(O/'trajectory_results.parquet').filter((C('ttl')==0)&C('proposal')&(C('request')>=limit2))
 uncertain=set(candidates.filter(C('native')&~C('valid'))['uid'].to_list())
 summary=[]
 for m,u in df.groupby('method'):
  chosen=u[u.allowed&(u.forecast>0)].sort_values(['uid','forecast','geometry'],ascending=[True,False,True]).drop_duplicates('uid')
  cat=test[~test.uid.isin(uncertain)].merge(chosen,how='left',on=['uid','request'])
  x=cat.delta_R.fillna(0);usd=cat.delta_USD.fillna(0)
  summary.append(dict(model=m,n=len(x),excluded=len(uncertain),selected=int(cat.geometry.count()),delta_R=float(x.sum()),mean_delta=float(x.mean()),individual_usd=float(usd.sum()),days=int((cat.request//D).nunique()),weeks=int(((cat.request//D+3)//7).nunique())))
  cat.fillna({'geometry':'G0_T0','delta_R':0.,'delta_USD':0.}).to_csv(W/(m+'.csv'),index=False)
 print(summary,flush=True)
 dump(O/'gate.json',dict(evaluation='exploratoria',decisions=summary,external_days=0,external_weeks=0,authorise_head=False,reason='Sin muestra independiente. Comparación limitada a modelos simples.'))
 stat('information:end')
def table_signals_uid():return pl.read_parquet(W/'signals.parquet').filter(C('proposal')).select('id','uid')
def table_signals():
 return pl.read_parquet(W/'signals.parquet').filter(C('proposal')).select('id','level5','level15','opposite').join(pl.read_csv(O/'volatility_noise.csv').select('id',C('decision_mid').alias('close0')),on='id')
if __name__=='__main__':run()
