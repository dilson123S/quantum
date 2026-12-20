"""Compare frozen continuation rankings on paired natural menus."""
import json
import numpy as np
import pandas as pd
from .momentum_study import OUT,PRIOR,KEY,HS,M,DAY
from .alpha_fit import book
POLICIES={'A_tecnica':None,'B_aleatoria':'random','C_actual':'continuation_ev','D_impulso':'i12','E_espacio':'room','F_expectativa':'p_net_r','G_ranking':'rank','eficiencia':'er12','menor_spread':'cheap','boost':'boost_ev'}
def pick(g,key):
    if key is None:return g.drop_duplicates('bound')
    return g.sort_values(key,ascending=False,kind='stable',na_position='last').drop_duplicates('bound').sort_values('bound')
def run():
    d=pd.read_pickle(OUT/'predictions.pkl');L=pd.read_pickle(PRIOR/'barriers.pkl')
    results=[];stages=[];quality=[];random=[];rankq=[];zeros=[]
    for fold in (0,1):
        legacy=pd.read_pickle(PRIOR/f'oos{fold}.pkl').query('continuation')
        zeros.append(dict(fold=fold,candidates=len(legacy),positive=int((legacy.continuation_ev>0).sum()),min_ev=legacy.continuation_ev.min(),max_ev=legacy.continuation_ev.max()))
        z=d[(d.fold==fold)&(d.h==30)&(d.bound%(60*M)==0)].merge(legacy[KEY+['continuation_ev']],on=KEY)
        z=z.sort_values(['bound','symbol']).reset_index(drop=True);z['cheap']=-z.spread_r;z['random']=np.random.default_rng(2710).random(len(z))
        for field in ('stage','location'):
            for k,g in z.groupby(field):
                stages.append(dict(fold=fold,field=field,id=k,n=len(g),net_r=g.net_r.mean(),mae=g.mae.mean(),mfe=g.mfe.mean(),first_quarter=g['first0.25'].mean()))
        for key in ('rank','p_net_r','i12','room','continuation_ev','boost_ev'):
            w=z.dropna(subset=[key]).copy();w['eligible']=w.groupby('bound').symbol.transform('size')>1
            w=w[w.eligible];cor=w.groupby('bound').apply(lambda a:a[key].rank().corr(a.net_r.rank()) if a[key].nunique()>1 and a.net_r.nunique()>1 else np.nan)
            w['bin']=pd.qcut(w[key].rank(method='first'),4,labels=False)
            for k,g in w.groupby('bin'):rankq.append(dict(fold=fold,score=key,quartile=k+1,n=len(g),net_r=g.net_r.mean(),mean_menu_spearman=cor.mean()))
        keys=np.sort(z.bound.unique());pairedkeys=set(z.loc[z.continuation_ev>0,'bound'])
        for mode in ('full','matched'):
            u=z if mode=='full' else z[z.bound.isin(pairedkeys)]
            if u.empty:continue
            base=book(pick(u,None)).reindex(keys,fill_value=0.)
            for name,key in POLICIES.items():
                pool=u[u.continuation_ev>0] if name=='C_actual' else u
                choices=pick(pool,key);v=book(choices).reindex(keys,fill_value=0.);delta=v-base
                daily=delta.groupby(delta.index//DAY).sum().to_numpy();ci=np.quantile(np.random.default_rng(2701).choice(daily,(1000,len(daily))).mean(axis=1),[.025,.975])
                cum=np.r_[0.,v.cumsum()];filled=v[v!=0];pf=v[v>0].sum()/-v[v<0].sum() if (v<0).any() else None
                results.append(dict(fold=fold,mode=mode,policy=name,menus=len(u.bound.unique()),submitted=len(choices),fills=len(filled),wins=(v>0).sum(),net=v.sum(),pf=pf,
                  dd=(np.maximum.accumulate(cum)-cum).max(),usd_per_entry=filled.mean(),usd_per_menu=v.sum()/u.bound.nunique(),new=((v>0)&(base==0)).sum(),
                  converted=((v>0)&(base<0)).sum(),amplified=((v>base)&(base>0)).sum(),sacrificed=((v<=0)&(base>0)).sum(),delta_day_ci=str(ci.tolist())))
                if mode=='full':
                    uu=choices[choices.bound.isin(filled.index)][KEY].merge(L,on=KEY)
                    for h,g in uu[uu.status=='covered'].groupby('h'):
                        quality.append(dict(fold=fold,policy=name,h=h,n=len(g),favorable=g.direction.astype(float).mean(),mfe=g.mfe.mean(),mae=g.mae.mean(),
                            first_sec=g.first_sec.median(),no_profit=g.first_sec.isna().mean(),quarter=g['net0.25'].eq(1).mean(),adverse=g['net0.25'].eq(-1).mean()))
            for seed in range(300):
                p=pick(u.assign(random=np.random.default_rng(seed).random(len(u))),'random')
                val=book(p);random.append(dict(fold=fold,mode=mode,seed=seed,net=val.sum(),fills=len(val)))
    for n,x in [('books',results),('quality',quality),('regimes',stages),('ranks',rankq),('random',random),('folds',zeros)]:
        pd.DataFrame(x).to_csv(OUT/(n+'.csv'),index=False)
if __name__=='__main__':run()
