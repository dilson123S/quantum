"""Fixed post-development dates; reconstruct unchanged hourly menus using Deriv ticks."""
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from .quote_microstructure import OUT,measurements,frozen
from .continuation_precision import feature_frames,features,structure,context,M,DAY,epoch
from .precision_advisory import bundle as precision
from .momentum_advisory import bundle as momentum
from .scenario_study import simulate,sequence,SPEC,bracket
from .feed import CRYPTOS,mt,bars,dt,connected
from .alpha_fit import book

def run():
    lo,hi=epoch('2026-12-02'),epoch('2026-12-10')
    with connected():
        raw={s:bars(s,mt.TIMEFRAME_M5,dt(lo-10*DAY),dt(hi-1)) for s in CRYPTOS}
        st=feature_frames(raw);mf=features(raw);seq={s:sequence(x) for s,x in raw.items()}
        rows=[];coverage=[]
        for s in CRYPTOS:
            spec=SPEC[s];minute=bars(s,mt.TIMEFRAME_M1,dt(lo-DAY),dt(hi-1))
            minute.index+=pd.Timedelta(minutes=1);blocks=minute.index.to_series().diff().ne(pd.Timedelta(minutes=1)).cumsum()
            m1=pd.concat([structure(g).iloc[20:] for _,g in minute.groupby(blocks) if len(g)>20])
            for day in range(lo,hi,DAY):
                tape=mt.copy_ticks_range(s,dt(day),dt(day+DAY),mt.COPY_TICKS_ALL)
                for hour in range(1,19):
                    bound=day+hour*60*M;ix=dt(bound);ok=tape is not None and len(tape)>0 and ix in mf[s].index
                    if ok:
                        t=tape['time_msc'];i=t.searchsorted(bound+15000);ok=i<len(t) and t[i]<=bound+25000
                    if not ok:coverage.append((bound,s,'unknown_open'));continue
                    f=mf[s].loc[ix];r=seq[s].loc[ix];side=int(f.side) if np.isfinite(f.side) else 0
                    if not f.valid or side==0:coverage.append((bound,s,'no_continuation'));continue
                    b,a=tape['bid'],tape['ask'];j=t.searchsorted(t[i]+30*M)
                    g=bracket(dict(side=side,dist=max(1.25*r.atr,r.price-r.lo if side>0 else r.hi-r.price)),b[i],a[i],spec,1)
                    if not g:coverage.append((bound,s,'invalid_geometry'));continue
                    if j>=len(t) or t[j]>t[i]+30*M+10000 or np.diff(t[i:j+1]).max()>60000:
                        coverage.append((bound,s,'unknown_path'));continue
                    coverage.append((bound,s,'priced'));risk=abs(g['entry']-g['stop']);spread=(a[i]-b[i])/risk
                    x=context(st[s].loc[ix],f,m1.loc[ix] if ix in m1.index else {},side,risk,spread)
                    x.update(measurements(t,b,a,bound,side));fill=simulate(t[i:j+1],b[i:j+1],a[i:j+1],g,spec,t[i]+30*M,'immediate',g['entry'],risk)
                    x.update(dict(zip(['entry_ms','entry','unit','end','net'],fill or [np.nan]*5)))
                    x.update(bound=bound,symbol=s,side=side,stage=f.stage,filled=bool(fill))
                    x['F_inputs']=dict(f,spread_r=spread)
                    if fill:
                        fi=t.searchsorted(fill[0]);ei=t.searchsorted(fill[3],side='right')
                        for h in (1,5,15):
                            k=t.searchsorted(fill[0]+h*M);x['dir'+str(h)]=int(side*(b[k]+a[k]-b[fi]-a[fi])>0) if k<len(t) and t[k]<=fill[0]+h*M+10000 else np.nan
                        mark=b[fi:ei] if side==1 else a[fi:ei];z=(side*(mark-fill[1])-spec['point']-fill[1]*.00015)*spec['trade_contract_size']/fill[2]
                        up=np.flatnonzero(z>=.25);down=np.flatnonzero(z<=-.25);x['q25']=int(len(up)>0 and (not len(down) or up[0]<down[0]))
                    rows.append(x)
    coverage=pd.DataFrame(coverage,columns=['bound','symbol','state']);coverage.to_csv(OUT/'new_coverage.csv',index=False)
    bad=coverage.loc[coverage.state.str.startswith('unknown'),'bound']
    d=pd.DataFrame(rows);d=d[~d.bound.isin(bad)].copy()
    _,p=frozen();X=d.reindex(columns=p['cols']);d['M1']=p['models']['q25'].predict_proba(X)[:,1];d['pdir5']=p['models']['dir5'].predict_proba(X)[:,1]
    _,pk=precision();cols,fits=pk['K2'];m,cal=fits['q25'];d['K2']=cal.predict_proba(m.decision_function(d[cols]).reshape(-1,1))[:,1]
    _,f=momentum();m,bias=f['models'][30,'net_r'];d['F']=m.predict(pd.DataFrame(d.F_inputs.tolist())[f['cols']])+bias
    rows=[];legs=[]
    for name in ['A','B','D','F','K2','M1']:
        choices=[]
        for _,g in d.sort_values(['bound','symbol']).groupby('bound'):
            if name in ('B','D'):g=g[g.stage==2]
            if len(g):choices.append(g.loc[g[name].idxmax()] if name in ('F','K2','M1') else g.loc[g.spread_r.idxmin()] if name=='D' else g.iloc[0])
        g=pd.DataFrame(choices);g=g[g.filled].sort_values('bound');v=book(g);a=g[g.bound.isin(v.index)];cum=np.r_[0,v.cumsum()]
        rows.append(dict(policy=name,fills=len(v),wins=(v>0).sum(),net=v.sum(),pf=v[v>0].sum()/-v[v<0].sum(),dd=max(np.maximum.accumulate(cum)-cum),expect_r=a.net.div(a.unit).mean(),dir1=a.dir1.mean(),dir5=a.dir5.mean(),dir15=a.dir15.mean(),q25=a.q25.mean()))
        legs.extend(dict(policy=name,bound=k,net=n) for k,n in v.items())
    pd.DataFrame(rows).to_csv(OUT/'new_period.csv',index=False);pd.DataFrame(legs).to_csv(OUT/'new_legs.csv',index=False)
    d.drop(columns='F_inputs').to_pickle(OUT/'new_opportunities.pkl')
if __name__=='__main__':
    with threadpool_limits(limits=1):run()
