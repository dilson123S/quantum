"""Bounded training and common-hour portfolio validation on the existing tick archive."""
import json
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression,Ridge
from .trajectory import OUT,COLS,predict
from .opportunity_discovery import OUT as PRIOR
from .complement_study import OUT as COMP
from .scenario_study import SPEC,ROOT,M,DAY,sequence,epoch
from .direction_portfolio import tape_day
from .pricing import bracket
from .alpha_fit import book

def first(mask):
    hits=np.flatnonzero(mask)
    return int(hits[0]) if len(hits) else None

def labels(r,z,t,b,a,j,g,sp,factor,offset,gap_ms=60000):
    sd=r.side;size=sp['trade_contract_size'];pt=sp['point']*factor
    # Include up to next UTC day; unresolved paths are explicitly right censored.
    t=t[j:];b=b[j:]+offset[0];a=a[j:]+offset[1];mid=(a+b)/2
    width=(a-b)*factor/2;entry=mid[0]+sd*(width[0]+pt);mark=mid-sd*width
    if min(sd*(mark[0]-g['stop']),sd*(g['target']-mark[0]))<max(sp['point']*sp['trade_stops_level'],sp['trade_tick_size']):return {}
    fee=entry*.00015*factor if r.symbol=='BTCUSD' else 0.
    unit=abs(entry-g['stop'])+2*pt+fee
    gap=first(np.diff(t)>gap_ms);cut=gap+1 if gap is not None else len(t)
    mark=mark[:cut];mid=mid[:cut];t=t[:cut]
    stop=sd*(mark-g['stop'])<=0;target=sd*(mark-g['target'])>=0;hit=first(stop|target)
    n=hit+1 if hit is not None else len(t)
    rr=(sd*(mark[:n]-entry)-pt-fee)/unit;disp=sd*(mid[:n]-mid[0])/unit
    out=dict(entry=entry,unit=unit*size,entry_ms=int(t[0]),end=int(t[n-1]),status='censored',follow_min=(t[n-1]-t[0])/M)
    for h in (1,3,5,15,30,60):
        k=t.searchsorted(t[0]+h*M)
        if k<len(t):out['dir'+str(h)]=float(sd*(mid[k]-mid[0])>0)
    for barrier in (.25,.5):
        k=first((rr>=barrier)|(rr<=-barrier))
        if k is not None:out['race'+str(int(barrier*100))]=float(rr[k]>0)
    for key,val in [('seconds_favorable',disp),('seconds_costs',rr)]:
        k=first(val>0)
        if k is not None:out[key]=(t[k]-t[0])/1000
    # Endogenous terminal labels are unknown when the end is unobserved.
    if hit is not None:
        tp=bool(target[hit]);px=mark[hit]-sd*pt*(0 if tp else 2)
        net=(sd*(px-entry)-fee)*size
        out.update(status='TP' if tp else 'SL',tp=int(tp),mfe=max(0.,rr.max()),mae=min(0.,rr.min(),net/(unit*size)),hit1=int(rr.max()>=1),
                   minutes=(t[hit]-t[0])/M,persist=np.average(disp[:-1]>0,weights=np.diff(t[:n])) if n>1 and t[n-1]>t[0] else float(disp[0]>0))
        if t[hit]//DAY==t[0]//DAY:out.update(net=net,r=net/(unit*size))
        else:out['status']+='_carry_unknown'
    if z is None:return out
    level= z.hi if sd>0 else z.lo
    distance=sd*(level-entry);out.update(obstacle_atr=distance/z.atr,obstacle_r=distance/unit,obstacle_tp=distance/abs(g['target']-entry))
    if distance>0:
        k=first(sd*(mark[:n]-level)>0)
        out['pierced']=1 if k is not None else 0 if hit is not None else np.nan
        if k is not None:
            sample=np.searchsorted(t[:n],t[k]+np.array([1,2,3])*M)
            if sample[-1]<n:out['accepted']=float(np.all(sd*(mark[sample]-level)>0))
    return out

def data():
    df=pd.read_pickle(PRIOR/'universe.pkl');df=df[df.bound<epoch('2026-12-02')]
    offsets=pd.read_csv(COMP/'costos.csv').set_index('symbol')
    recorded=[];test_start=epoch('2026-11-18')
    for s,rows in df.groupby('symbol'):
        sp=SPEC[s];seq=sequence(pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl'))
        for day,sh in rows.groupby(rows.bound//DAY*DAY):
            t,b,a=tape_day(s,int(day));ln=len(t)
            if (ROOT/f'evolution26/results/archive/{s}_{int(day+DAY)}.npz').exists():
                xx,bb,aa=tape_day(s,int(day+DAY));t=np.r_[t,xx];b=np.r_[b,bb];a=np.r_[a,aa]
            for r in sh.itertuples():
                i=t.searchsorted(r.bound+15000);z=seq.loc[pd.to_datetime(r.bound,unit='ms',utc=True)]
                if i>=ln:continue
                g=bracket(dict(side=r.side,dist=max(1.25*z.atr,z.price-z.lo if r.side==1 else z.hi-z.price)),b[i],a[i],sp,1)
                if not g:continue
                base=dict(bound=r.bound,symbol=s,side=r.side)
                if not pd.notna(r.entry_ms):
                    recorded.append(dict(base,factor=1.,status='sin_fill'));continue
                j=t.searchsorted(r.entry_ms)
                if j>=ln or t[j]!=r.entry_ms:
                    recorded.append(dict(base,factor=1.,status='sin_tick'));continue
                # Most paths mature early. Expand lazily for survivors to keep raw processing bounded.
                for fac in ([1.,1.5,2.] if r.bound>=test_start else [1.]):
                    end=min(len(t),max(j+1,t.searchsorted(r.entry_ms+65*M)+1))
                    off=(offsets.at[s,'bid_offset'],offsets.at[s,'ask_offset'])
                    v=labels(r,z,t[:end],b[:end],a[:end],j,g,sp,fac,off)
                    if v.get('status')=='censored' and end<len(t) and v['end']==t[end-1]:
                        v=labels(r,z,t,b,a,j,g,sp,fac,off)
                    recorded.append(dict(base,factor=fac,**(v or dict(status='geometria_invalida'))))
    paths=pd.DataFrame(recorded)
    features=df.drop(columns=[k for k in paths if k in df and k not in ('bound','symbol','side')])
    d=features.merge(paths,on=['bound','symbol','side']);d['key']=d.symbol+'/'+d.side.astype(str)
    OUT.mkdir(exist_ok=True);d.to_pickle(OUT/'trajectory_labels.pkl')
    return d

def fit(train,cols=COLS):
    x=train[cols].astype(float).values;med=np.nanmedian(x,axis=0);x=np.where(np.isfinite(x),x,med);sc=x.std(axis=0);sc[sc<1e-6]=1
    X=np.clip((x-med)/sc,-6,6);model=dict(median=med.tolist(),scale=sc.tolist(),weights={})
    for field in ('tp','r','minutes','persist','dir15','hit1','mfe','mae'):
        y=train[field];m=y.notna()
        reg=LogisticRegression(C=.25,max_iter=500) if field=='tp' else Ridge(alpha=50.)
        reg.fit(X[m],y[m]);model['weights'][field]=np.r_[reg.intercept_,reg.coef_.flatten()].tolist()
    model.update(rent=max(0.,train.r.mean())/max(1,train.minutes.mean()),sd=float(train.r.std()),win=float(train.loc[train.tp==1,'r'].mean()),loss=float(train.loc[train.tp==0,'r'].mean()))
    return model

def run():
    d=data();cut=epoch('2026-11-18');tr=d[(d.factor==1)&(d.bound<cut-125*M)&(d.end<cut-65*M)&d.net.notna()]
    model=fit(tr);file=OUT/'frozen.json'
    raw=json.dumps(model,sort_keys=True,allow_nan=False)
    if file.exists() and file.read_text()!=raw:raise RuntimeError('Candidato ya congelado con otros parámetros')
    file.write_text(raw);validate(d,model,cut)

def validate(d,model,cut):
    picks=pd.read_csv(COMP/'decisiones.csv');base=picks[picks.policy.isin(['P0','P1','P4'])]
    d=d[d.bound.isin(base.bound)].copy()
    # Sealed choice uses original menu features. Do not exclude a candidate because its future is censored.
    u=pd.read_pickle(PRIOR/'universe.pkl');u=u[u.bound.isin(base.bound)].copy();u['key']=u.symbol+'/'+u.side.astype(str)
    pred=predict(u,model);u=pd.concat([u,pred.add_prefix('p_')],axis=1);u.to_pickle(OUT/'pronosticos.pkl')
    choices=base[['policy','bound','key']].to_dict('records')
    rng=np.random.default_rng(271210)
    for b,g in u.sort_values('key').groupby('bound'):
        for p in ('T1','T2','T3'):choices.append(dict(policy=p,bound=b,key=g.loc[g['p_'+p].idxmax(),'key']))
        for seed in range(100):choices.append(dict(policy='random'+str(seed),bound=b,key=rng.choice(g.key)))
    menu=pd.DataFrame(choices);menu.to_csv(OUT/'decisiones.csv',index=False)
    stats=[];entries=[]
    for fac,paths in d.groupby('factor'):
        merged=menu.merge(paths,on=['bound','key'],how='left').sort_values('bound')
        books={}
        for p,g in merged.groupby('policy'):
            if p.startswith('random') and fac!=1:continue
            fills=g[g.net.notna()];v=book(fills);books[p]=v
            unknown=g[g.key.notna() & (g.status.isna()|g.status.isin(['censored','TP_carry_unknown','SL_carry_unknown','sin_tick']))]
            cutoff=unknown.bound.min() if len(unknown) else np.inf
            prefix=v[v.index<cutoff];curve=np.r_[0,v.cumsum()]
            admitted=fills[fills.bound.isin(v.index)]
            stats.append(dict(policy=p,factor=fac,net=v.sum(),fills=len(v),wins=(v>0).sum(),dd=max(np.maximum.accumulate(curve)-curve),pf=v[v>0].sum()/-v[v<0].sum() if (v<0).any() else None,unknown=len(unknown),prefix_net=prefix.sum(),prefix_fills=len(prefix),occupied_hours=admitted.minutes.sum()/60,
                per_signal_r=fills.r.mean(),usd_per_menu=v.sum()/g.bound.nunique(),no_fill_or_invalid=g.status.isin(['sin_fill','geometria_invalida']).sum(),tp_rate=fills.tp.mean(),dir5=fills.dir5.mean(),no_move=(fills.mfe<.25).mean()))
        ref=books['P1']
        for row in stats:
            if row['factor']!=fac:continue
            a,b=books[row['policy']].align(ref,fill_value=0)
            row.update(delta=(a-b).sum(),new=((a>0)&(b==0)).sum(),converted=((a>0)&(b<0)).sum(),sacrificed=((a<=0)&(b>0)).sum(),introduced=((a<0)&(b>=0)).sum())
    pd.DataFrame(stats).to_csv(OUT/'carteras.csv',index=False)
    z=u[['bound','key','p_tp','p_r']].merge(d[d.factor==1],on=['bound','key']).dropna(subset=['r'])
    z['bucket']=pd.cut(z.p_tp,[0,.30,.35,.40,.45,.50,1],include_lowest=True)
    z.groupby('bucket',observed=True).agg(n=('tp','size'),p=('p_tp','mean'),observed=('tp','mean'),pred_r=('p_r','mean'),actual_r=('r','mean')).to_csv(OUT/'calibracion.csv')
    print(pd.DataFrame(stats).query("factor==1 and not policy.str.startswith('random')",engine='python').round(3).to_string(index=False))
if __name__=='__main__':run()
