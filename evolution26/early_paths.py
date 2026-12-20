"""Reconstruct paired natural births and transition forecasts from dated quote archives."""
from pathlib import Path
import hashlib,json
import numpy as np
import pandas as pd
from .early_impulse import OUT,states
from .momentum_study import ROOT,CRYPTOS,M,DAY,dt
from .direction_portfolio import tape_day
from .alpha_discovery import SPEC
from .pricing import bracket,settlement
from .alpha_fit import epoch

TRANS=[('compress','birth'),('birth','accelerate'),('accelerate','continue'),('accelerate','exhaust'),('continue','decelerate'),('pullback','continue')]

def phases_from_minutes(minutes,offset):
    g=minutes.resample('5min',offset=f'{offset}min',closed='left',label='left')
    bar=g.agg(dict(open='first',high='max',low='min',close='last'))
    bar=bar[g.close.count()==5].assign(tick_volume=1,spread=0)
    # states expects broker bars aligned to UTC five-minute grid.
    shift=pd.Timedelta(minutes=offset);bar.index-=shift
    f=states(bar);f.index+=shift
    # Discard warm-up after genuine gaps.
    valid=f.index.to_series().diff().ne(pd.Timedelta(minutes=5)).cumsum()
    return f[f.groupby(valid).cumcount()>=32]

def run():
    OUT.mkdir(exist_ok=True);hist=[];paths=[]
    for s in CRYPTOS:
        files=sorted((ROOT/'evolution26/results/archive').glob(s+'_*.npz'))
        raw=pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl');native=states(raw)
        native['lo']=raw.low.rolling(4).min().set_axis(raw.index+pd.Timedelta(minutes=5))
        native['hi']=raw.high.rolling(4).max().set_axis(raw.index+pd.Timedelta(minutes=5))
        native['price']=raw.close.set_axis(raw.index+pd.Timedelta(minutes=5))
        minutes=[];days=[]
        for file in files:
            day=int(file.stem.split('_')[-1])
            if not epoch('2026-10-09')<=day<epoch('2026-12-02'):continue
            t,b,a=tape_day(s,day)
            if len(t)<2:continue
            bid=pd.Series(b,index=pd.to_datetime(t,unit='ms',utc=True))
            minutes.append(bid.resample('1min').ohlc().dropna());days.append(day)
        if not minutes:continue
        m=pd.concat(minutes).sort_index();offsets={n:phases_from_minutes(m,n) for n in (1,3)}
        sp=SPEC[s];pt=sp['point'];cs=sp['trade_contract_size'];last_free={1:0,-1:0}
        for day in days:
            t,b,a=tape_day(s,day)
            rows=native.loc[dt(day+30*M):dt(day+18*60*M)]
            for r in rows.itertuples():
                if not np.isfinite(r.atr) or not r.side:continue
                stamp=int(r.Index.timestamp()*1000);side=int(r.side);i=np.searchsorted(t,stamp+15000)
                if i>=len(t) or t[i]>stamp+25000:continue
                g=bracket(dict(side=side,dist=max(1.25*r.atr,r.price-r.lo if side==1 else r.hi-r.price)),b[i],a[i],sp,1)
                if not g:continue
                for h in (1,3,5,15,30):
                    f=offsets[h] if h in offsets else native
                    ix=r.Index+pd.Timedelta(minutes=h);j=np.searchsorted(t,t[i]+h*M)
                    if ix not in f.index or j>=len(t) or np.diff(t[i:j+1]).max()>60000:continue
                    dest=f.loc[ix];next_state=dest.phase if dest.side==side else 'opposite'
                    leg=settlement(g,t[i:j+1],b[i:j+1],a[i:j+1],t[i]+h*M,sp,1)
                    hist.append((s,stamp,h,r.phase,next_state,r.efficiency,g['unit'],leg['net']/g['unit']))
                if not r.early or r.previous=='birth' or stamp<last_free[side]:continue
                last_free[side]=stamp+30*M
                j=np.searchsorted(t,t[i]+30*M)
                if j>=len(t) or np.diff(t[i:j+1]).max()>60000:continue
                times=t[i:j+1];bid=b[i:j+1];ask=a[i:j+1];mark=bid if side==1 else ask;entry=ask if side==1 else bid
                risk=abs(g['entry']-g['stop']);triggers={'early':0,'better':None,'original':None,'structure':None}
                if r.pressure_change>=0:
                    ids=np.flatnonzero(side*(entry+side*pt-g['entry'])<=-.10*risk)
                    if len(ids):triggers['better']=ids[0]
                for step in range(0,30,5):
                    ix=r.Index+pd.Timedelta(minutes=step)
                    if ix not in native.index:continue
                    fut=native.loc[ix];k=np.searchsorted(times,stamp+step*M+15000)
                    if fut.side==side:
                        if triggers['original'] is None and fut.continuation:triggers['original']=k
                        if triggers['structure'] is None and fut.breakout>0:triggers['structure']=k
                for name,k in triggers.items():
                    net=0.;mae=delay=improve=None;filled=False
                    if k is not None and k<len(times):
                        fill=np.searchsorted(times,times[k],'right')
                        if fill<len(times)-1 and times[fill]-times[k]<=10000:
                            px=entry[fill]+side*pt
                            valid=min((side*(mark[:fill+1]-g['stop'])).min(),(side*(g['target']-mark[:fill+1])).min())>0
                            valid &= min(side*(mark[fill]-g['stop']),side*(g['target']-mark[fill]))>=max(sp['trade_tick_size'],pt*sp['trade_stops_level'])
                            if valid and (name!='better' or side*(px-g['entry'])<=-.1*risk):
                                geo=dict(g,entry=px,mid=(ask[fill]+bid[fill])/2,fee=px*cs*.00015)
                                leg=settlement(geo,times[fill:],bid[fill:],ask[fill:],times[-1],sp,1)
                                unit=(abs(px-g['stop'])+2*pt+px*.00015)*cs
                                filled=True;net=leg['net']/unit;improve=side*(g['entry']-px)/risk
                                ux=np.searchsorted(times,min(leg['end'],times[fill]+M),side='right')
                                excursion=(side*(mark[fill:ux]-px)-pt-px*.00015)*cs/unit;mae=min(0,excursion.min())
                                pos=np.flatnonzero(excursion>0);delay=(times[fill+pos[0]]-times[fill])/1000 if len(pos) else None
                    paths.append(dict(symbol=s,bound=stamp,side=side,arm=name,filled=filled,net_r=net,mae_1m=mae,first_s_1m=delay,price_r=improve))
    paths=pd.DataFrame(paths);paths.to_csv(OUT/'birth_paths.csv',index=False)
    hist=pd.DataFrame(hist,columns=['symbol','bound','h','prior','dest','eff','unit','net_r']);result=[];summ=[];bundle={}
    for fold,(a,b,c) in enumerate([('2026-10-23','2026-10-28','2026-11-05'),('2026-11-12','2026-11-18','2026-12-02')]):
        a,b,c=map(epoch,(a,b,c))
        z=paths[paths.bound.between(b,c-125*M)].pivot(index=['symbol','bound'],columns='arm',values='net_r')
        for arm in z:
            v=z[arm];ref=z.original
            summ.append(dict(fold=fold,arm=arm,episodes=len(z),fills=v.ne(0).sum(),wins=v.gt(0).sum(),net_r=v.sum(),expectancy=v.mean(),
                new=((v>0)&(ref==0)).sum(),converted=((v>0)&(ref<0)).sum(),amplified=((v>ref)&(ref>0)).sum(),sacrificed=((v<=0)&(ref>0)).sum()))
        for h in (1,3,5,15,30):
            for src,dest in TRANS:
                g=hist[(hist.h==h)&(hist.prior==src)].copy();tr=g[g.bound<a-125*M];te=g[g.bound.between(b,c-125*M)].copy()
                if tr.empty or te.empty:continue
                # Smoothed empirical conditional forecast by symbol and prior efficiency.
                threshold=tr.eff.median();grp=lambda df:df.symbol+np.where(df.eff>=threshold,'_high','_low')
                prior=(tr.dest.eq(dest).sum()+1)/(len(tr)+2)
                by=tr.dest.eq(dest).groupby(grp(tr)).agg(['sum','count']);probs=(by['sum']+12*prior)/(by['count']+12)
                if fold==1:
                    bundle[f'{h}:{src}:{dest}']=dict(eff_cut=float(threshold),prior=float(prior),probabilities=probs.to_dict(),train=len(tr))
                pred=grp(te).map(probs).fillna(prior);y=te.dest.eq(dest)
                result.append(dict(fold=fold,h=h,source=src,destination=dest,n=len(te),predicted=pred.mean(),observed=y.mean(),
                    baseline=prior,brier=(pred-y).pow(2).mean(),baseline_brier=(prior-y.astype(float)).pow(2).mean(),
                    conditional_mean_r=te.loc[y,'net_r'].mean(),high_pred_mean_r=te.loc[pred>prior,'net_r'].mean()))
    encoded=json.dumps(bundle,sort_keys=True,allow_nan=False).encode()
    (OUT/'phase_probabilities.json').write_bytes(encoded)
    (OUT/'phase_probabilities.sha256').write_text(hashlib.sha256(encoded).hexdigest())
    pd.DataFrame(result).to_csv(OUT/'transitions.csv',index=False);pd.DataFrame(summ).to_csv(OUT/'birth_comparison.csv',index=False)
if __name__=='__main__':run()
