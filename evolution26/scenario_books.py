"""Shared menu specification for retrospective books and the live observer."""
import numpy as np
import pandas as pd
from .scenario_study import OUT,KEY,M,DAY
from .momentum_study import OUT as MOM
from .early_study import metrics
from .alpha_fit import book

POLICIES=('A','B','C','D','E_birth','F','H','I','J')
def choose(rows):
    m=rows.sort_values(['symbol','side','arm'],kind='stable')
    immediate=m[m.arm=='immediate'];continuation=immediate[immediate.continuation]
    s2=continuation[continuation.stage==2];early=immediate[immediate.early==1]
    def best(g,key=None,minimum=False):
        if g.empty:return None
        if key is None:return g.index[0]
        g=g.dropna(subset=[key])
        if g.empty:return None
        return g[key].idxmin() if minimum else g[key].idxmax()
    picks=dict(A=best(continuation),B=best(s2),C=best(continuation,'spread_r',True),
        D=best(s2,'spread_r',True),E_birth=best(early),F=best(continuation,'F'))
    for pol,pool in [('H',immediate),('I',m),('J',m)]:
        idx=best(pool,pol)
        if idx is not None:
            r=m.loc[idx]
            # Wait only when technical evidence is weak AND estimated adverse economics
            # extend beyond a model residual allowance. Other instruments compete first.
            if r[pol]+.25*r.unc<0 and r['eff']<.30 and r['bos']<=0 and r['rejection']<=0:idx=None
        picks[pol]=idx
    return picks

def run():
    pred=pd.read_pickle(OUT/'predictions.pkl');market=pd.read_pickle(OUT/'market.pkl')
    legacy=pd.read_pickle(MOM/'predictions.pkl').query('h==30')[KEY+['fold','p_net_r']].rename(columns={'p_net_r':'F'})
    pred=pred.merge(legacy,on=KEY+['fold'],how='left')
    out=[];audit=[];seeds=[];deltas=[]
    for fold,full in pred.groupby('fold'):
        full=full.reset_index(drop=True)
        for universe,q in [('hourly',full[full.bound%(60*M)==0]),('birth_clock',full[full.bound.isin(market.loc[market.early==1,'bound'])])]:
            menus={};pool={};eligible=market[market.family.notna()].groupby('bound').size()
            for b,g in q.groupby('bound'):
                if len(g[g.arm=='immediate'])!=eligible.get(b):continue
                if universe=='hourly' and g[g.continuation].F.isna().any():continue
                menus[b]=choose(g);pool[b]=g
            if not menus:continue
            for b,ps in menus.items():
                for p,ix in ps.items():
                    if ix is not None:
                        r=full.loc[ix];audit.append(dict(fold=fold,universe=universe,bound=b,policy=p,symbol=r.symbol,side=r.side,
                            family=r.family,arm=r.arm,filled=r.filled,net_r=r.realized))
            for mode in ('natural','paired_D','paired_E'):
                times=sorted(menus)
                if mode!='natural':
                    anchor='D' if mode=='paired_D' else 'E_birth'
                    times=[t for t in times if all(menus[t][k] is not None for k in (anchor,'A','H','I','J'))]
                if not times:continue
                def curve(ids):
                    z=full.loc[ids];return book(z[z.filled].sort_values('bound'))
                def picks(p):return [menus[t][p] for t in times if menus[t][p] is not None]
                baseline=curve(picks('A'));refd=curve(picks('D'));nd=len(set(t//DAY for t in times))
                for pol in POLICIES:
                    if pol=='F' and universe!='hourly':continue
                    ids=picks(pol);v=curve(ids);me=metrics(v,baseline,times)
                    if mode!='natural' and len(ids)!=len(times):continue
                    p0=v.reindex(times,fill_value=0.);a0=baseline.reindex(times,fill_value=0.)
                    out.append(dict(fold=fold,universe=universe,mode=mode,policy=pol,menus=len(times),proposed=len(ids),**me,
                      loss_introduced=int(((p0<0)&(a0>=0)).sum()),missed_A=int(((a0>0)&(p0<=0)).sum()),vs_D=v.sum()-refd.sum(),
                      expectancy_trade=v.mean(),expectancy_menu=v.sum()/len(times),daily=len(v)/nd))
                    if mode=='natural' and pol in ('H','I','J','D') and universe=='hourly':
                        # Matched decision hours, daily instrument quotas, same timing types.
                        groups={};lookup={}
                        for ix in ids:
                            r=full.loc[ix];groups.setdefault(r.bound//DAY,[]).append((r.bound,r.symbol,r.arm,r.side))
                            for z in pool[r.bound].itertuples():lookup[r.bound,z.symbol,z.arm,z.side]=z.Index
                        for seed in range(150):
                            rng=np.random.default_rng(seed);random=[]
                            for items in groups.values():
                                sy=[k[1] for k in items]
                                for i,j in rng.integers(len(items),size=(5*len(items),2)):
                                    ti,_,ai,di=items[i];tj,_,aj,dj=items[j]
                                    if (ti,sy[j],ai,di) in lookup and (tj,sy[i],aj,dj) in lookup:sy[i],sy[j]=sy[j],sy[i]
                                random.extend(lookup[t,s,arm,side] for (t,_,arm,side),s in zip(items,sy))
                            random_net=curve(random).sum();seeds.append(dict(fold=fold,policy=pol,seed=seed,candidate=v.sum(),random=random_net,
                                changed=sum(i!=j for i,j in zip(ids,random))))
    pd.DataFrame(out).to_csv(OUT/'books.csv',index=False);pd.DataFrame(audit).to_csv(OUT/'picks.csv',index=False)
    pd.DataFrame(seeds).to_csv(OUT/'placebos.csv',index=False)
if __name__=='__main__':run()
