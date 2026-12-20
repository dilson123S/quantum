"""Group ablation complements and conditional OOS diagnostics on immutable market windows."""
import numpy as np
import pandas as pd
from sklearn.metrics import log_loss,roc_auc_score
from threadpoolctl import threadpool_limits
from .direction_models import make_model,FOLDS,masks
from .direction_study import OUT,M
from .feed import DAY
from .entry_direction import SEED


def run():
    F=pd.read_pickle(OUT/'features.pkl')
    Y=pd.read_pickle(OUT/'labels.pkl');cols=[c for c in F if c not in ('symbol','bound','atr','er1')]
    d=F[F.bound%(15*M)==0].merge(Y[Y.h==30],on=['bound','symbol'])
    tr,_,_,te=masks(d,FOLDS[-1]);model=make_model('logistic').fit(d.loc[tr,cols],d.direction[tr])
    v=d[te].copy().reset_index(drop=True);v['day']=v.bound//DAY;v['slot']=(v.bound%DAY)//(15*M)
    lookup=v.set_index(['symbol','day','slot']);days=np.sort(v.day.unique())
    rng=np.random.default_rng(SEED);shuffled=np.roll(days,int(rng.integers(1,len(days))))
    idx=pd.MultiIndex.from_arrays([v.symbol,v.day.map(dict(zip(days,shuffled))),v.slot])
    perm=lookup.reindex(idx)
    valid=perm.bound.notna().to_numpy()
    X=v[cols].loc[valid].copy();y=v.direction[valid];nz=y!=0
    def measures(x):
        p=model.predict_proba(x)
        return log_loss(y,p),roc_auc_score(y[nz]>0,(p[:,2]-p[:,0])[nz])
    loss,auc=measures(X);results=[]
    for c in cols:
        x=X.copy();x[c]=perm[c].to_numpy()[valid]
        l,a=measures(x);results.append(dict(variable=c,n=len(x),day_blocks=len(days),increase_loss=l-loss,drop_auc=auc-a))
    pd.DataFrame(results).sort_values('increase_loss',ascending=False).to_csv(OUT/'atribucion_variables.csv',index=False)
    v['h4']=np.sign(v.t240_v3);v['m5']=np.sign(v.v3)
    v['continues_h4']=np.sign(v.return_mid)==v.h4;v['continues_m5']=np.sign(v.return_mid)==v.m5
    v.groupby(['h4','m5','phase']).agg(n=('bound','size'),days=('day','nunique'),continues_h4=('continues_h4','mean'),
        continues_m5=('continues_m5','mean'),buy_atr=('long_net','mean'),sell_atr=('short_net','mean')).to_csv(OUT/'contradicciones.csv')
    leaders=[]
    for (sym,phase),u in v.groupby(['symbol','phase']):
        if len(u)<20:continue
        for lead in ('BTCUSD','ETHUSD','SOLUSD','XRPUSD'):
            if lead==sym:continue
            daily=u.groupby('day').apply(lambda z:z['cross_'+lead+'_lag'].corr(z.return_mid) if len(z)>=8 else np.nan).dropna()
            leaders.append(dict(symbol=sym,phase=phase,other=lead,n=len(u),days=len(daily),
                mean_day_lag_correlation=daily.mean(),positive_days=(daily>0).sum()))
    pd.DataFrame(leaders).to_csv(OUT/'liderazgo_por_regimen.csv',index=False)


if __name__=='__main__':
    with threadpool_limits(limits=2):run()

