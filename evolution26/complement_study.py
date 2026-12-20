"""Paired development audit. Applies frozen decisions before looking up outcomes."""
import json
import sqlite3
import numpy as np
import pandas as pd
from .opportunity_discovery import OUT as PRIOR
from .complementary import portfolios
from .scenario_study import SPEC,KEY,DAY,M,sequence
from .continuation_precision import OUT as PREC
from .feed import ROOT,connected,mt,dt,now,CRYPTOS
from .alpha_fit import book
from .pricing import bracket,settlement
from .direction_portfolio import tape_day
from .direction_study import quote_tuple

OUT=PRIOR.parent/'complementary_20261210'

def offsets(c):
    rows=[]
    for s in CRYPTOS:
        end=c.execute('select max(broker) from alpha_direct where symbol=?',(s,)).fetchone()[0]
        start=end-3600000
        direct=c.execute('select broker,bid,ask,receipt from alpha_direct where symbol=? and broker between ? and ? order by broker',(s,start,end)).fetchall()
        t,b,a=quote_tuple(mt.copy_ticks_range(s,dt(start),dt(end+1000),mt.COPY_TICKS_ALL))
        stamps,bids,asks,receipt=np.asarray(direct).T
        idx=np.minimum(t.searchsorted(stamps),len(t)-1);valid=t[idx]==stamps
        left=bids[valid]-b[idx[valid]];right=asks[valid]-a[idx[valid]]
        lb,ra=np.median(left),np.median(right)
        for i in np.flatnonzero(np.diff(stamps)>15000):
            inner=t.searchsorted(stamps[i+1])-t.searchsorted(stamps[i],side='right')
            rows.append(dict(symbol=s,start=int(stamps[i]),end=int(stamps[i+1]),archive_interior=int(inner)))
        yield s,(lb,ra),dict(symbol=s,n=int(valid.sum()),bid_offset=lb,ask_offset=ra,
            max_residual=max(abs(left-lb).max(),abs(right-ra).max()),direct_spread=np.median(asks-bids),
            archive_spread=np.median(a[idx[valid]]-b[idx[valid]]),latency_ms=np.median(receipt-stamps)),rows

def study():
    OUT.mkdir(exist_ok=True)
    c=sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True)
    with connected(): matched=list(offsets(c))
    offsets_by_symbol={s:v for s,v,_,_ in matched}
    pd.DataFrame([r for _,_,r,_ in matched]).to_csv(OUT/'costos.csv',index=False)
    pd.DataFrame(matched[-1][-1]).to_csv(OUT/'brechas.csv',index=False)
    me=pd.read_csv(PRIOR/'mechanisms.csv')
    me[['symbol','side']]=me.key.str.split('/',expand=True);me['side']=me.side.astype(int)
    u=pd.read_pickle(PRIOR/'universe.pkl').merge(me,on=KEY,suffixes=('','_menu')).merge(
        pd.read_pickle(PREC/'prediction.pkl').query('fold==1')[KEY+['K2q25']],on=KEY,how='left')
    selections=[];rng=np.random.default_rng(2713)
    for bound,g in u.groupby('bound'):
        orig=g[g.continuation]
        tech=orig.key.min() if len(orig) else None
        k2=orig.loc[orig.K2q25.idxmax(),'key'] if len(orig) else None
        extras={}
        for mechanism in 'ABCDEF':
            subset=g[g[mechanism]].sort_values(['forecast','key'],ascending=[False,True])
            extras[mechanism]=subset.key.iloc[0] if len(subset) else None
        eligible=g[g.key.isin(extras.values())].sort_values(['forecast','key'],ascending=[False,True])
        extras['joint']=eligible.key.iloc[0] if len(eligible) else None
        picks=portfolios(k2,tech,extras)
        for n in range(100):picks['random'+str(n)]=k2 or (rng.choice(sorted(g.key)) if extras['joint'] else None)
        for p,key in picks.items():
            base=tech if p in ('P0','P7') else k2
            selections.append(dict(policy=p,bound=bound,key=key,reference=base,exclusive=bool(key and not base)))
    selections=pd.DataFrame(selections);selections.to_csv(OUT/'decisiones.csv',index=False)
    seq={s:sequence(pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl')) for s in CRYPTOS}
    extra=[];details=[]
    for (s,day),group in u[u.filled.eq(True)].groupby(['symbol',u.bound//DAY*DAY]):
        day=int(day);t,b,a=tape_day(s,day);sp=SPEC[s];size=sp['trade_contract_size'];point=sp['point']
        for r in group.itertuples():
            i=t.searchsorted(r.bound+15000);j=t.searchsorted(r.entry_ms);side=r.side
            z=seq[s].loc[pd.to_datetime(r.bound,unit='ms',utc=True)]
            geom=bracket(dict(side=side,dist=max(1.25*z.atr,z.price-z.lo if side==1 else z.hi-z.price)),b[i],a[i],sp,1)
            if not geom:continue
            expiry=t[i]+30*M;end=t.searchsorted(expiry)+1
            mids=(a[j:end]+b[j:end])/2;midmax=(side*(mids-mids[0])*size/r.unit).max()
            stop,target=geom['stop'],geom['target']
            last=r.entry_ms;out='censored';ex_ms=None
            for step in range(4):
                dd=day+step*DAY
                if not (ROOT/f'evolution26/results/archive/{s}_{dd}.npz').exists():break
                xx,bb,aa=tape_day(s,dd);start=j if step==0 else 0
                xx=xx[start:];mark=(bb if side==1 else aa)[start:]
                if not len(xx):break
                gaps=np.flatnonzero(np.diff(np.r_[last,xx])>60000);limit=gaps[0] if len(gaps) else len(xx)
                hits=np.flatnonzero((side*(mark[:limit]-stop)<=0)|(side*(mark[:limit]-target)>=0))
                if len(hits):
                    k=hits[0];out='SL' if side*(mark[k]-stop)<=0 else 'TP';ex_ms=int(xx[k])
                    px=mark[k]-side*2*point*(out=='SL')
                    break
                if len(gaps):break
                last=xx[-1]
            carry=bool(ex_ms and int(r.entry_ms)//DAY!=ex_ms//DAY)
            details.append(dict(bound=r.bound,key=r.key,mid_mfe_r=midmax,vol=z.atr/z.price,bracket=out,end_bracket=ex_ms,carry_unknown=carry,
                bracket_r_before_financing=((px-r.entry)*side*size-geom['fee'])/r.unit if ex_ms else None))
            for factor in (1.,1.5,2.):
                lb,ra=offsets_by_symbol[s];bq=b[j:end]+lb;aq=a[j:end]+ra
                mid=(aq[0]+bq[0])/2;spread=aq[0]-bq[0]
                entry=mid+side*factor*(spread/2+point);mark=mid-side*factor*spread/2
                if min(side*(mark-stop),side*(target-mark))<max(sp['trade_tick_size'],point*sp['trade_stops_level']):continue
                fee=entry*size*.00015*factor
                leg=settlement(dict(geom,entry=entry,mid=mid,fee=fee),t[j:end],bq,aq,expiry,sp,factor)
                if leg:extra.append(dict(key=r.key,bound=r.bound,cost=factor,symbol=s,entry_ms=r.entry_ms,entry=entry,unit=(abs(entry-stop)+2*point*factor)*size+fee,end=leg['end'],net=leg['net']))
    di=pd.DataFrame(details);di.to_csv(OUT/'brackets.csv',index=False)
    labelled=u.merge(di,on=['bound','key']).dropna(subset=['net_r']).copy()
    labelled['regime']=np.sign(labelled.h4*labelled.side);labelled['hour']=pd.to_datetime(labelled.bound,unit='ms',utc=True).dt.hour
    labelled['volatility']=pd.cut(labelled.vol,[0,.001,.003,.01,np.inf])
    def describe(g):
        return dict(n=len(g),dir=g.direction.mean(),r30=g.net_r.mean(),mid_fails=(g.mid_mfe_r<.25).mean(),brackets_priced=g.bracket_r_before_financing.count(),
                    r30_paired=g.loc[g.bracket_r_before_financing.notna()&~g.carry_unknown,'net_r'].mean(),bracket_r=g.loc[~g.carry_unknown,'bracket_r_before_financing'].mean())
    strata=[]
    for field in ['symbol','regime','phase','hour','volatility','family','bos']:
        for (level,side),g in labelled.groupby([field,'side'],observed=True,dropna=False):
            strata.append(dict(field=field,level=level,side=side,**describe(g)))
    for m in 'ABCDEF':
        for side,g in labelled[labelled[m]].groupby('side'):strata.append(dict(field='mechanism',level=m,side=side,**describe(g)))
    pd.DataFrame(strata).to_csv(OUT/'escenarios.csv',index=False)
    out=[];df=pd.DataFrame(extra);common=['bound','key','symbol','entry_ms','entry','end','net','unit']
    for source in ('archivo','directo_modelado'):
        for factor in (1.,1.5,2.):
            history=u[u.filled.eq(True)].copy()
            if factor>1:
                for name in ['entry','end','net','unit']:history[name]=history[name+str(factor)]
            g=history[common].dropna() if source=='archivo' else df[df.cost==factor]
            records={};data=selections.merge(g,on=['key','bound']).sort_values('bound')
            for p,h in data.groupby('policy'):
                if p.startswith('random') and (source!='archivo' or factor!=1):continue
                records[p]=book(h)
            for p,v in records.items():
                ref=records['P0' if p in ('P0','P7') else 'P1']
                ex=selections.query('policy==@p and exclusive').bound
                e=v[v.index.isin(ex)];missing=ref[~ref.index.isin(v.index)]
                curve=np.r_[0,v.cumsum()]
                out.append(dict(source=source,stress=factor,policy=p,fills=len(v),wins=(v>0).sum(),net=v.sum(),delta=v.sum()-ref.sum(),pf=v[v>0].sum()/-v[v<0].sum() if (v<0).any() else None,dd=max(np.maximum.accumulate(curve)-curve),exclusive_signals=len(ex),exclusive_fills=len(e),exclusive_wins=(e>0).sum(),exclusive_losses=(e<0).sum(),exclusive_net=e.sum(),exclusive_expect=e.sum()/len(ex) if len(ex) else None,missing_ref_wins=(missing>0).sum(),missing_ref_net=missing.sum(),reference_resize_delta=v.sum()-ref.sum()-e.sum()+missing.sum()))
    pd.DataFrame(out).to_csv(OUT/'carteras.csv',index=False)

if __name__=='__main__':study()
