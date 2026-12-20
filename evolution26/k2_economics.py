"""Controlled economic attribution of the unchanged K2 continuation score."""
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression,Ridge
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import roc_auc_score,mean_pinball_loss
from threadpoolctl import threadpool_limits
from .continuation_precision import OUT as PREC,LOC,PREV,DAY,M,FOLDS,epoch
from .quote_microstructure import OUT as MICRO,scenario
from .direction_portfolio import tape_day
from .feed import connected
from .scenario_model import pipeline
from .alpha_fit import book,SPEC
from evolution.capital import available

OUT=MICRO.parent/'k2_economic_20261210'
KEY=['bound','symbol','side']
GROUPS={'localizacion':['age','distance','room','room_r','close_pos','extensions'],'eficiencia':['er3','er8','persistence','concentration'],'costos':['spread_r'],'pares':['relative','lead','correlation']}


def paths(data):
    records=[]
    with connected():
        for (s,day),g in data[data.filled].groupby(['symbol',data.bound//DAY*DAY]):
            t,b,a=tape_day(s,int(day));sp=SPEC[s];size=sp['trade_contract_size'];pt=sp['point'];tick=sp['trade_tick_size']
            for r in g.itertuples():
                i=t.searchsorted(r.entry_ms);j=t.searchsorted(r.end,'right');k=t.searchsorted(r.bound+15000)
                if i>=j or k>=len(t) or t[i]!=r.entry_ms:continue
                side=r.side;entry=r.entry;dist=r.unit/size-2*pt-entry*.00015
                sl=entry-side*dist;seal=(a[k] if side==1 else b[k])+side*pt
                tp=(np.ceil if side==1 else np.floor)((seal+side*1.6*abs(seal-sl))/tick)*tick
                mark=b if side==1 else a
                mid0=(b[i]+a[i])/2;endmid=(b[j-1]+a[j-1])/2
                gross=side*(endmid-mid0)*size
                path=(side*(mark[i:j]-entry)-pt-entry*.00015)*size/r.unit
                row=dict(bound=r.bound,symbol=s,side=side,sl=sl,tp_price=tp,dist_tp_r=side*(tp-entry)*size/r.unit,
                        gross_r=gross/r.unit,cost_r=(gross-r.net)/r.unit,mfe=max(0,path.max()),mae=min(0,path.min()),
                        recover=int(path.max()>0),hit50=int(path.max()>=.5),hit1=int(path.max()>=1),hit15=int(path.max()>=1.5),
                        persist=int(bool(r.dir5 and r.dir15)) if np.isfinite([r.dir5,r.dir15]).all() else np.nan)
                # Right-censor at day end or first missing minute. Find the first broker-side barrier.
                upto=t.searchsorted(min(day+DAY,r.entry_ms+24*60*M));marks=mark[i:upto]
                hits=np.flatnonzero((side*(marks-sl)<=1e-9)|(side*(marks-tp)>=-1e-9))
                if len(hits):
                    n=hits[0]
                    if np.diff(t[i:i+n+1]).max(initial=0)<=60000:
                        row['bracket_tp']=int(side*(marks[n]-tp)>=-1e-9)
                        row['bracket_minutes']=(t[i+n]-r.entry_ms)/M
                records.append(row)
    return data.drop(columns=['mfe'],errors='ignore').merge(pd.DataFrame(records),on=KEY,how='left',validate='one_to_one')


def choose(d,score):
    g=d.sort_values(['bound','symbol']);return g.loc[g.groupby('bound')[score].idxmax()].sort_values('bound')


def account(g):
    eq=peak=opening=8000.;day=None;streak=0;busy=0;rows=[]
    for r in g.itertuples():
        if not r.filled or r.entry_ms<=busy:continue
        if day!=r.bound//DAY:day=r.bound//DAY;opening=eq
        try:budget=available(eq,opening,peak,0,0,streak)
        except ValueError:continue
        s=SPEC[r.symbol]
        def rounded(money,equity):
            cap=min(money/r.unit,equity/(r.entry*s['margin_per_price_lot']),s['volume_max'])
            return max(0,s['volume_min']+np.floor((cap-s['volume_min'])/s['volume_step']+1e-10)*s['volume_step']) if cap>=s['volume_min'] else 0
        lot=rounded(budget,eq)
        if not lot:continue
        net=lot*r.net
        rows.append(dict(bound=r.bound,symbol=r.symbol,side=r.side,entry=r.entry,unit=r.unit,lot=lot,streak=streak,equity=eq,net=net,
                         normalized40=40*r.net/r.unit,fixed40=rounded(40,8000)*r.net,
                         equity_only=rounded(available(eq,opening,peak,0,0,0),eq)*r.net,budget=budget))
        eq+=net;peak=max(peak,eq);busy=r.end;streak=streak+1 if net<0 else 0
    return pd.DataFrame(rows)


def run():
    OUT.mkdir(exist_ok=True);hist=pd.read_pickle(MICRO/'sample.pkl');dec=pd.read_pickle(MICRO/'new_opportunities.pkl').assign(original=True)
    d=paths(pd.concat([hist,dec],ignore_index=True));d['net_r']=d.net/d.unit;d['phase']=[scenario(x,x['side']) for x in d.to_dict('records')]
    d.to_pickle(OUT/'evidence.pkl');published=pd.read_csv(PREC/'picks.csv')
    p=pd.read_pickle(PREC/'prediction.pkl')[KEY+['fold','K2q25']]
    anchors=pd.read_csv(PREV/'picks.csv').query("universe=='hourly'")
    summaries=[];bins=[];abl=[];skill=[];economics=[];quant=[];legs=[]
    for fold,(a,b,c) in enumerate([*FOLDS,(FOLDS[-1][0],'2026-12-02','2026-12-10')]):
        lo,start,end=map(epoch,(a,b,c));tr=d[d.bound<lo-125*M].dropna(subset=['net_r']);ca=d[d.bound.between(lo,epoch(FOLDS[min(fold,1)][1])-125*M)].dropna(subset=['net_r'])
        if fold==2:w=d[d.bound>=start].copy()
        else:
            w=d[d.original&d.bound.isin(anchors[anchors.fold==fold].bound)].merge(p[p.fold==fold],on=KEY)
            w['K2']=w.K2q25
        for drop,omit in [('entero',[])]+[(s,[s]) for s in LOC]+list(GROUPS.items()):
            cols=[s for s in LOC if s not in omit]
            mod=pipeline(LogisticRegression(C=.1,max_iter=250)).fit(tr[cols],tr.q25)
            cal=LogisticRegression(C=.5).fit(mod.decision_function(ca[cols]).reshape(-1,1),ca.q25)
            w['ab']=cal.predict_proba(mod.decision_function(w[cols]).reshape(-1,1))[:,1]
            sel=choose(w,'ab');v=book(sel[sel.filled]);valid=w.dropna(subset=['q25'])
            abl.append(dict(period=fold,omit=drop,net=v.sum(),fills=len(v),auc=roc_auc_score(valid.q25,valid.ab)))
        win=pipeline(LogisticRegression(C=.1)).fit(tr[LOC],tr.net_r>0)
        pr=win.predict_proba(w[LOC])[:,1];ev=0
        for sign,weight in [(True,pr),(False,1-pr)]:
            part=tr[(tr.net_r>0)==sign]
            mod=pipeline(Ridge(alpha=150)).fit(part[LOC],part.net_r)
            val=mod.predict(w[LOC]);ev+=weight*(np.maximum(val,0) if sign else np.minimum(val,0))
        w['EV']=ev;w['cheap']=-w.spread_r
        for y in ['dir1','dir5','dir15','recover','q25','hit50','hit1','hit15','persist','bracket_tp']:
            fit=tr.dropna(subset=[y]);te=w.dropna(subset=[y])
            if fit[y].nunique()<2 or te.empty:continue
            mod=pipeline(LogisticRegression(C=.1)).fit(fit[LOC],fit[y]);w['p_'+y]=mod.predict_proba(w[LOC])[:,1]
            pp=w.loc[te.index,'p_'+y];skill.append(dict(period=fold,y=y,n=len(te),auc=roc_auc_score(te[y],pp) if te[y].nunique()>1 else None,brier=np.mean((te[y]-pp)**2),pred=pp.mean(),observed=te[y].mean()))
        prob=w[['p_recover','p_hit50','p_hit1','p_hit15']].to_numpy()
        for y in ['net_r','mfe','mae']:
            sample=tr.dropna(subset=[y]);test=w.dropna(subset=[y])
            qs=[]
            for alpha in [.1,.5,.9]:
                model=pipeline(GradientBoostingRegressor(loss='quantile',alpha=alpha,n_estimators=35,max_depth=2,random_state=2712)).fit(sample[LOC],sample[y])
                qs.append(model.predict(test[LOC]))
            qs=np.array(qs).T;cross=(np.diff(qs)<0).any(axis=1);ordered=np.sort(qs,axis=1)
            quant.append(dict(period=fold,y=y,n=len(test),cross=cross.sum(),coverage=((test[y]>=ordered[:,0])&(test[y]<=ordered[:,2])).mean(),median_loss=mean_pinball_loss(test[y],ordered[:,1]),probability_violations=(np.diff(prob,axis=1)>0).any(axis=1).sum(),menus=len(w)))
        for pol in ['K2','cheap','EV']+(['M1'] if fold==2 else []):
            sel=choose(w,pol);v=account(sel);v['period']=fold;v['policy']=pol;legs.append(v)
            actual=sel.merge(v[['bound','lot','equity','streak','budget']],on='bound')
            eq=np.r_[0,v.net.cumsum()]
            economics.append(dict(period=fold,policy=pol,net=v.net.sum(),fills=len(v),wins=(v.net>0).sum(),fixed=v.fixed40.sum(),pf=v.loc[v.net>0,'net'].sum()/-v.loc[v.net<0,'net'].sum(),dd=max(np.maximum.accumulate(eq)-eq),expect_r=actual.net_r.mean(),per_menu=v.net.sum()/len(sel)))
            if pol=='K2':
                actual=actual.copy();actual['band']=pd.cut(actual.net_r,[-np.inf,0,.25,.5,1,np.inf],labels=['perdida_o_cero','0-.25','.25-.5','.5-1','>1'])
                actual['period']=fold;bins.append(actual)
    pd.concat(bins).to_pickle(OUT/'k2_selected.pkl');pd.concat(legs).to_csv(OUT/'legs.csv',index=False)
    for name,rows in [('economics',economics),('ablations',abl),('probabilities',skill),('quantiles',quant)]:pd.DataFrame(rows).to_csv(OUT/(name+'.csv'),index=False)

if __name__=='__main__':
    with threadpool_limits(limits=1):run()
