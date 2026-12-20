"""Books on unchanged continuation menus, sized with the existing portfolio rules."""
import pandas as pd
import numpy as np
from .continuation_precision import OUT,MOM,PREV,KEY,M,DAY
from .precision_advisory import choose
from .alpha_fit import book
from .early_study import metrics

def run():
    d=pd.read_pickle(OUT/'prediction.pkl')
    old=pd.read_pickle(MOM/'predictions.pkl').query('h==30')[KEY+['fold','p_net_r']];d=d.merge(old,on=KEY+['fold'],how='left')
    # Match exactly the hours previously valued for A, including hours with no continuation.
    prior=pd.read_csv(PREV/'picks.csv').query("universe=='hourly'")
    results=[];random=[];legs=[];symbols=[];ablation=[];modelcal=[]
    for fold,u in d.groupby('fold'):
        u=u[u.bound.isin(prior[prior.fold==fold].bound)].sort_values(['bound','symbol','side']).reset_index(drop=True)
        menus={};pools={};anchors=sorted(prior[prior.fold==fold].bound.unique())
        for b,g in u.groupby('bound'):
            o=g[g.original];s=o[o.stage==2]
            if o.empty or o.p_net_r.isna().any():continue
            picks=choose(g);picks.update(A=o.index[0],F=o.p_net_r.idxmax(),B=s.index[0] if len(s) else None,D=s.spread_r.idxmin() if len(s) else None,
                cheap=o.spread_r.idxmin(),individual_EV=o.K2net_r.idxmax(),momentum=o.v12.idxmax(),M5=o.M5dir5.idxmax())
            menus[b]=picks;pools[b]=o
        for pol in next(iter(menus.values())):
            for mode,ts in [('natural',anchors),('matched_B',[b for b in menus if menus[b]['B'] is not None])]:
                ids=[menus[b][pol] for b in ts if b in menus and menus[b][pol] is not None];w=u.loc[ids]
                a=u.loc[[menus[b]['A'] for b in ts if b in menus]];base=book(a[a.filled])
                for stress in (1.,1.5,2.):
                    z=w[w.filled].copy();ref=a[a.filled].copy()
                    if stress>1:
                        for obj in (z,ref):
                            for k in ('entry','net','end','unit'):obj[k]=obj[k+str(stress)]
                            obj.dropna(subset=['net'],inplace=True)
                    v=book(z);base=book(ref);me=metrics(v,base,ts)
                    actual=z[z.bound.isin(v.index)];vr=v.reindex(ts,fill_value=0);ar=base.reindex(ts,fill_value=0)
                    results.append(dict(fold=fold,mode=mode,stress=stress,policy=pol,menus=len(ts),**me,
                        new_losses=((vr<0)&(ar>=0)).sum(),exp_r=actual.net.div(actual.unit).mean(),usd_entry=v.mean(),per_day=len(v)/len(set(t//DAY for t in ts)),
                        **{k:actual[k].mean() for k in ('dir1','dir3','dir5','dir15','pay','q25','no_quarter','mae1','mfe','seconds')}))
                    if stress==1 and mode=='natural':
                        legs.extend(dict(fold=fold,policy=pol,symbol=r.symbol,bound=r.bound,side=r.side,original=r.original,net=v[r.bound]) for r in actual.itertuples())
            if pol in ('K1','K2','K3','F'):
                ids=[ps[pol] for ps in menus.values() if ps[pol] is not None];sel=u.loc[ids];base=book(sel[sel.filled])
                lookup={(r.bound,r.symbol,r.original):r.Index for r in u[u.original|u.counter_ok].itertuples()}
                for seed in range(200):
                    rng=np.random.default_rng(seed);rnd=[]
                    for day,w in sel.groupby(sel.bound//DAY):
                        times=w.bound.to_numpy();sy=w.symbol.to_numpy().copy();original=w.original.to_numpy()
                        lut=lookup
                        for i,j in rng.integers(len(w),size=(5*len(w),2)):
                            if (times[i],sy[j],original[i]) in lut and (times[j],sy[i],original[j]) in lut:sy[i],sy[j]=sy[j],sy[i]
                        rnd.extend(lut[t,s,o] for t,s,o in zip(times,sy,original))
                    w=u.loc[rnd];random.append(dict(fold=fold,policy=pol,seed=seed,net=book(w[w.filled]).sum(),candidate=base.sum(),changed=sum(a!=b for a,b in zip(rnd,ids))))
        for (sym,reg),g in u[u.original&u.filled].groupby(['symbol','regime']):
            v=book(g.sort_values('bound'));symbols.append(dict(fold=fold,symbol=sym,phase=reg,n=len(g),fills=len(v),net=v.sum(),expectancy_r=g.net_r.mean(),room_r=g.room_r.median(),spread_r=g.spread_r.median(),relative=g.relative.median(),lead=g.lead.median(),correlation=g.correlation.median(),dir5=g.dir5.mean(),p_dir5=g.K1dir5.mean()))
        for sym,g in u[u.original&u.filled].groupby('symbol'):
            for y,p in [('dir5','K1dir5'),('q25','K2q25')]:
                modelcal.append(dict(fold=fold,symbol=sym,target=y,n=len(g),observed=g[y].mean(),forecast=g[p].mean(),brier=((g[y]-g[p])**2).mean()))
    for n,v in [('books',results),('placebos',random),('picks',legs),('by_symbol_phase',symbols),('by_symbol_calibration',modelcal)]:pd.DataFrame(v).to_csv(OUT/(n+'.csv'),index=False)
if __name__=='__main__':run()
