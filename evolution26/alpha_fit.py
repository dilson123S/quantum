"""Chronological opportunity-specific models and paired constrained economic trials."""
import hashlib,json
import numpy as np
import pandas as pd
import joblib
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score,mutual_info_score
from scipy.stats import binomtest
from evolution.capital import available
from .alpha_discovery import OUT,COLS,NAMES,SPEC,M,DAY

def epoch(d):return int(pd.Timestamp(d,tz='UTC').timestamp()*1000)
def auc(y,p):return roc_auc_score(y,p) if len(np.unique(y))>1 else None
def score(model,cal,x):
    return cal.predict_proba(model.decision_function(x).reshape(-1,1))[:,1]

def book(rows):
    eq=peak=opening=8000.;day=None;busy=streak=0;out={}
    for r in rows.itertuples():
        if r.bound//DAY!=day:day=r.bound//DAY;opening=eq
        if r.entry_ms<=busy:continue
        try:limit=available(eq,opening,peak,0,0,streak)
        except ValueError:continue
        sp=SPEC[r.symbol];cap=min(limit/r.unit,eq/(r.entry*sp['margin_per_price_lot']),sp['volume_max'])
        lot=sp['volume_min']+np.floor((cap-sp['volume_min'])/sp['volume_step']+1e-10)*sp['volume_step']
        if lot<sp['volume_min']:continue
        net=r.net*lot;eq+=net;peak=max(peak,eq);busy=r.end;streak=streak+1 if net<0 else 0
        out[r.bound]=net
    return pd.Series(out,dtype=float)

def train():
    df=pd.read_pickle(OUT/'market.pkl').dropna(subset=['net','y']);df=df[df.y!=2].copy()
    labels=pd.read_pickle(OUT/'barriers.pkl')
    df=df.merge(labels[labels.h==5][['bound','symbol','side','direction']],on=['bound','symbol','side'])
    diagnostics=[];economics=[];control=[];predictions=[];precursors=[]
    for fold,(a,b,c) in enumerate([('2026-10-23','2026-10-28','2026-11-05'),('2026-11-12','2026-11-18','2026-12-02')]):
        a,b,c=map(epoch,(a,b,c));tr=df[df.bound<a-125*M];cal=df[df.bound.between(a,b-125*M)];test=df[df.bound.between(b,c-125*M)].copy()
        test['best']=-np.inf;bundle={}
        for name in NAMES:
            u=tr[tr[name]];v=cal[cal[name]];z=test[test[name]]
            y=u.y.eq(1);target=v.y.eq(1)
            if min(y.value_counts().min(),target.value_counts().min())<4 or min(y.nunique(),target.nunique())<2:continue
            m=make_pipeline(SimpleImputer(),StandardScaler(),LogisticRegression(C=.1,max_iter=300)).fit(u[COLS],y)
            pl=LogisticRegression(C=.3).fit(m.decision_function(v[COLS]).reshape(-1,1),target)
            p=score(m,pl,z[COLS]);pcal=score(m,pl,v[COLS])
            # An economic mapping fitted on the calibration segment, keeping all nonwinning paths.
            from sklearn.linear_model import Ridge
            value=Ridge(alpha=.5).fit(pcal[:,None],v.net/v.unit)
            ev=value.predict(p[:,None]);test.loc[z.index,name+'_ev']=ev
            test.loc[z.index,'best']=np.maximum(test.loc[z.index,'best'],ev)
            bundle[name]=(m,pl,value)
            diagnostics.append(dict(fold=fold,family=name,train=len(u),calibration=len(v),test=len(z),days=z.bound.floordiv(DAY).nunique(),
                auc=auc(z.y.eq(1),p),base=z.y.eq(1).mean(),brier=np.mean((p-z.y.eq(1).astype(float))**2),net_r=(z.net/z.unit).mean()))
            for col in COLS+['prior_'+str(k) for k in (1,3,5,10,15,30)]:
                edge=u[col].median();high=u[col]>edge;mask=z[col]>edge
                sub=z[mask];base=z.y.eq(1).mean()
                # Daily paired lift signs for familywise correction across the declared precursor set.
                d=z.assign(high=mask,win=z.y.eq(1)).groupby([z.bound//DAY,'high']).win.mean().unstack()
                diff=(d[True]-d[False]).dropna() if True in d and False in d else pd.Series(dtype=float)
                pv=binomtest(int((diff>0).sum()),len(diff),.5).pvalue if len(diff) else 1.
                precursors.append(dict(fold=fold,family=name,feature=col,mi_train=mutual_info_score(high,y),median_train=edge,lift=sub.y.eq(1).mean()/base if base else None,
                    net_r=(sub.net/sub.unit).mean(),p_familywise=min(1,pv*len(NAMES)*(len(COLS)+6))))
        if fold==1 and not (OUT/'frozen.sha256').exists():joblib.dump(bundle,OUT/'frozen.joblib')
        test.to_pickle(OUT/f'oos{fold}.pkl')
        # Every policy reserves one opportunity per hour, leaving room for the 30-min horizon.
        z=test[test.bound%(60*M)==0].sort_values(['bound','symbol','side']);idx=np.sort(z.bound.unique())
        menus={k:z[z[k]] for k in ('original','pullback','dynamic')}
        menus.update({f'S{i}':z[z.state==i] for i in (3,4,5)})
        for name in bundle:menus[name]=z[z[name+'_ev']>0].sort_values(name+'_ev',ascending=False,kind='stable')
        menus['selector']=z[z.best>0].sort_values('best',ascending=False,kind='stable')
        taken={k:d.drop_duplicates('bound').sort_values('bound') for k,d in menus.items()}
        ref=book(taken['original']).reindex(idx,fill_value=0.)
        for policy,rows in taken.items():
            y=book(rows).reindex(idx,fill_value=0.);days=np.unique(idx//DAY)
            daily=(y-ref).groupby(idx//DAY).sum().to_numpy()
            ci=np.quantile(np.random.default_rng(2701).choice(daily,(1000,len(days))).mean(axis=1),[.025,.975])
            economics.append(dict(fold=fold,policy=policy,eligible=len(idx),entered=int((y!=0).sum()),wins=int((y>0).sum()),net=y.sum(),
                pf=y[y>0].sum()/-y[y<0].sum() if (y<0).any() else None,new=int(((y>0)&(ref==0)).sum()),
                converted=int(((y>0)&(ref<0)).sum()),sacrificed=int(((y<=0)&(ref>0)).sum()),amplified=int(((y>ref)&(ref>0)).sum()),
                delta_ci=ci.tolist(),usd_per_window=y.mean(),favorable5=rows.direction.astype(float).mean()))
            if len(rows):
                pairs=rows[['bound','symbol','side']].merge(z,on=['bound','symbol'],suffixes=('_chosen',''))
                groups=[g for _,g in pairs.groupby('bound') if len(g)==2]
                if not groups:continue
                left=pd.DataFrame([g.iloc[0] for g in groups]).reset_index(drop=True);right=pd.DataFrame([g.iloc[1] for g in groups]).reset_index(drop=True)
                assert np.array_equal(left.bound,right.bound)
                def faster(d):
                    return [(r.bound,r.entry_ms,r.end,r.unit,r.net,r.entry,SPEC[r.symbol]) for r in d.itertuples()]
                l,r=faster(left),faster(right);nets=[]
                for seed in range(1000):
                    coins=np.random.default_rng(seed).integers(2,size=len(l));eq=peak=opening=8000.;day=None;streak=0;busy=0
                    for j,coin in enumerate(coins):
                        ts,entry,end,unit,net,px,sp=(r if coin else l)[j]
                        if ts//DAY!=day:day=ts//DAY;opening=eq
                        if entry<=busy:continue
                        try:budget=available(eq,opening,peak,0.,0.,streak)
                        except ValueError:continue
                        cap=min(budget/unit,eq/(px*sp['margin_per_price_lot']),sp['volume_max'])
                        lot=sp['volume_min']+np.floor((cap-sp['volume_min'])/sp['volume_step']+1e-10)*sp['volume_step']
                        if lot<sp['volume_min']:continue
                        eq+=lot*net;busy=end;peak=max(eq,peak);streak=streak+1 if net<0 else 0
                    nets.append(eq-8000)
                matched=book(rows[rows.bound.isin(left.bound)]).sum()
                control.append(dict(fold=fold,policy=policy,pairs=len(l),seeds='0..999',matched_net=matched,q025=np.quantile(nets,.025),
                    median=np.median(nets),q975=np.quantile(nets,.975),fraction_ge=np.mean(np.asarray(nets)>=matched)))
    for k,v in [('skills',diagnostics),('economics',economics),('random',control),('precursors',precursors)]:pd.DataFrame(v).to_csv(OUT/(k+'.csv'),index=False)
    print(pd.DataFrame(economics).query('fold==1')[['policy','entered','wins','net','converted','sacrificed']].to_string(index=False))
if __name__=='__main__':train()


