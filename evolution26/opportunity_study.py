"""Bounded common-hour experiment with both directions and no signal filter."""
import json
import numpy as np
import pandas as pd
from .opportunity_discovery import OUT,phase,assess
from .scenario_study import OUT as PREV,KEY,SPEC,M,DAY,epoch,sequence
from .direction_portfolio import tape_day
from .pricing import bracket,settlement
from .alpha_fit import book
from .feed import ROOT
from .entry_direction import feature_frames
from .continuation_precision import OUT as PREC

def train(g):
    targets=['direction','race','mfe','mae','displacement','persist','seconds','net_r','hit25','hit50','hit100','hit150','hit200']
    model={}
    for cols in [['side'],['side','phase'],['symbol','side','phase']]:
        for k,h in g.groupby(cols):
            if h.bound.nunique()<30:continue
            vals=h[targets].mean();model['/'.join(map(str,k))]=dict(n=int(h.bound.nunique()),**{j:float(v) if pd.notna(v) else None for j,v in vals.items()})
    return model

def study():
    OUT.mkdir(exist_ok=True)
    m=pd.read_pickle(PREV/'market.pkl');m=m[m.bound.mod(60*M)==0].copy()
    paths=pd.read_pickle(PREV/'paths.pkl');paths=paths[paths.bound.isin(m.bound)]
    # Keep unfilled proposals in the pre-decision universe.
    df=m.merge(paths[paths.arm=='immediate'][KEY+['filled','entry_ms','entry','unit','end','net']],on=KEY,how='left')
    raw={s:pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl') for s in m.symbol.unique()}
    frames=feature_frames(raw);seq={s:sequence(v) for s,v in raw.items()}
    rows=[]
    for (s,day),g in df.groupby(['symbol',df.bound//DAY*DAY]):
        sp=SPEC[s];t,b,a=tape_day(s,int(day));size=sp['trade_contract_size']
        for r in g.itertuples():
            idx=pd.to_datetime(r.bound,unit='ms',utc=True);i=t.searchsorted(r.bound+15000)
            if i==len(t):continue
            z=seq[s].loc[idx];sd=r.side;geo=bracket(dict(side=sd,dist=max(1.25*z.atr,z.price-z.lo if sd==1 else z.hi-z.price)),b[i],a[i],sp,1)
            if not geo:continue
            row=dict(bound=r.bound,symbol=s,side=sd,failed_against=bool(sd*frames[s].loc[idx].failed<0),h4=sd*frames[s].loc[idx].t240_state)
            rows.append(row)
            if pd.isna(r.filled) or not r.filled:continue
            fi=t.searchsorted(r.entry_ms);j=t.searchsorted(t[i]+30*M)
            if j>=len(t) or t[j]>t[i]+30*M+10000 or np.diff(t[fi:j+1]).max(initial=0)>60000:continue
            tt=t[fi:j+1];mark=b[fi:j+1] if sd>0 else a[fi:j+1]
            rr=(sd*(mark-r.entry)-sp['point']-r.entry*.00015)*size/r.unit
            mid=(b[fi:j+1]+a[fi:j+1])/2;disp=sd*(mid-mid[0])*size/r.unit
            up=np.flatnonzero(rr>=.25);dn=np.flatnonzero(rr<=-.25);pay=np.flatnonzero(rr>0)
            h=rr.max()
            row.update(direction=float(disp[-1]>0),race=float(len(up)>0 and (not len(dn) or tt[up[0]]<tt[dn[0]])),mfe=max(0,h),mae=min(0,rr.min()),displacement=disp[-1],persist=np.mean(disp>0),seconds=(tt[pay[0]]-tt[0])/1000 if len(pay) else np.nan,net_r=r.net/r.unit)
            for v in [.25,.5,1,1.5,2]:row['hit'+str(round(v*100))]=int(h>=v)
            future=(b if sd>0 else a)[fi:];hits=np.flatnonzero((sd*(future-geo['stop'])<=1e-9)|(sd*(future-geo['target'])>=-1e-9))
            if len(hits) and np.diff(t[fi:fi+hits[0]+1]).max(initial=0)<=60000:row['bracket_tp']=float(sd*(future[hits[0]]-geo['target'])>=-1e-9)
            for factor in (1.5,2.):
                px=mid[0]+sd*((a[fi]-b[fi])*factor/2+sp['point']*factor);startmark=mid[0]-sd*(a[fi]-b[fi])*factor/2
                if min(sd*(startmark-geo['stop']),sd*(geo['target']-startmark))<max(sp['trade_tick_size'],sp['point']*sp['trade_stops_level']):continue
                geo2=dict(geo,entry=px,mid=mid[0],fee=px*size*.00015*factor)
                trade=settlement(geo2,tt,b[fi:j+1],a[fi:j+1],t[i]+30*M,sp,factor)
                if trade:
                    for k,v in dict(entry=px,unit=(abs(px-geo['stop'])+2*sp['point']*factor+px*.00015*factor)*size+geo2['fee'],net=trade['net'],end=trade['end']).items():row[k+str(factor)]=v
    df=df.merge(pd.DataFrame(rows),on=KEY,how='left');df['phase']=[phase(x) for x in df.to_dict('records')]
    df.to_pickle(OUT/'universe.pkl')
    tr=df[df.bound<epoch('2026-11-18')-125*M].dropna(subset=['net_r']);model=train(tr)
    (OUT/'frozen.json').write_text(json.dumps(model,allow_nan=False,sort_keys=True))
    te=df[df.bound.between(epoch('2026-11-18'),epoch('2026-12-02')-125*M)].copy()
    # Obtain the frozen K2 ranking for all continuation candidates, including missing entry paths.
    preds=pd.read_pickle(PREC/'prediction.pkl').query('fold==1')[KEY+['K2q25']]
    te=te.merge(preds,on=KEY,how='left')
    items=[];opportunities=[];rng=np.random.default_rng(2713)
    for bound,g in te.groupby('bound'):
        if g.filled.isna().any():continue
        rows={f"{x['symbol']}/{x['side']}":x for x in g.to_dict('records')}
        options,picks=assess(rows,model,{})
        orig=g[g.continuation]
        # A missing continuation score makes this entire pair indeterminate.
        if orig.K2q25.isna().any():continue
        k2=orig.loc[orig.K2q25.idxmax()] if len(orig) else None
        picks['K2']=f'{k2.symbol}/{k2.side}' if k2 is not None else None
        picks['technical']=min((k for k,x in rows.items() if x['continuation']),default=None)
        for seed in range(100):picks['random'+str(seed)]=rng.choice(sorted(rows))
        for k,o in options.items():opportunities.append(dict(bound=bound,key=k,**o['mechanisms'],phase=o['phase'],forecast=o['forecast']['net_r']))
        for name,k in dict(picks,better=picks['joint'],confirm=picks['joint'],retest=picks['joint'] if picks['joint'] and rows[picks['joint']]['resumption'] else None,accel=picks['joint'] if picks['joint'] and rows[picks['joint']]['acc']>0 else None).items():
            if k:
                rec=rows[k];items.append(dict(policy=name,bound=bound,symbol=rec['symbol'],side=rec['side'],arm={'retest':'better','accel':'confirm','better':'better','confirm':'confirm'}.get(name,'immediate')))
    pd.DataFrame(opportunities).to_csv(OUT/'mechanisms.csv',index=False)
    picks=pd.DataFrame(items);fills=picks.merge(paths,on=KEY+['arm'],how='left')
    fills=fills.merge(te[KEY+[k+str(v) for k in ['entry','end','net','unit'] for v in (1.5,2.)]],on=KEY,how='left')
    books={};summary=[]
    for name,g in fills.groupby('policy'):
        g=g[g.filled.eq(True)].sort_values('bound')
        for stress in [1.,1.5,2.]:
            if stress>1 and (name in ['retest','accel','better','confirm'] or name.startswith('random')):continue
            w=g.copy()
            if stress>1:
                for k in ('entry','end','net','unit'):w[k]=w[k+str(stress)]
                w=w.dropna(subset=['net'])
            books[name,stress]=book(w)
    times=sorted(set(x['bound'] for x in opportunities))
    # Reprice delayed fills on their actual tick path. Keep the trigger and fill time
    # fixed to isolate execution costs, and reject invalid post-stress geometry.
    for name in ('better','confirm','retest','accel'):
        obs=fills[(fills.policy==name)&fills.filled.eq(True)].sort_values('bound')
        variants={1.5:[],2.:[]}
        for r in obs.itertuples():
            sym=r.symbol;side=r.side;sp=SPEC[sym];pt=sp['point'];size=sp['trade_contract_size']
            t,b,a=tape_day(sym,r.bound//DAY*DAY);i=t.searchsorted(r.bound+15000);j=t.searchsorted(r.entry_ms);z=seq[sym].loc[pd.to_datetime(r.bound,unit='ms',utc=True)]
            geo=bracket(dict(side=side,dist=max(1.25*z.atr,z.price-z.lo if side>0 else z.hi-z.price)),b[i],a[i],sp,1)
            expiry=t[i]+30*M;end=t.searchsorted(expiry)+1;mid=(b[j]+a[j])/2
            for factor,subset in variants.items():
                width=(a[j]-b[j])*factor/2;px=mid+side*(width+factor*pt);mark=mid-side*width
                if min(side*(mark-geo['stop']),side*(geo['target']-mark))<max(sp['trade_tick_size'],sp['trade_stops_level']*pt):continue
                gg=dict(geo,entry=px,mid=mid,fee=px*size*.00015*factor)
                leg=settlement(gg,t[j:end],b[j:end],a[j:end],expiry,sp,factor)
                if leg:subset.append(dict(bound=r.bound,entry_ms=r.entry_ms,symbol=sym,net=leg['net'],end=leg['end'],unit=(abs(px-gg['stop'])+2*pt*factor)*size+gg['fee'],entry=px))
        for factor,subset in variants.items():books[name,factor]=book(pd.DataFrame(subset))
    for (name,stress),v in books.items():
        y=v.reindex(times,fill_value=0);ref=books['K2',stress].reindex(times,fill_value=0);cum=np.r_[0,y.cumsum()]
        summary.append(dict(policy=name,cost=stress,menus=len(times),fills=len(v),wins=(v>0).sum(),net=v.sum(),expect_usd=y.mean(),pf=v[v>0].sum()/-v[v<0].sum() if (v<0).any() else np.nan,dd=max(np.maximum.accumulate(cum)-cum),new=((y>0)&(ref==0)).sum(),converted=((y>0)&(ref<0)).sum(),amplified=((y>ref)&(ref>0)).sum(),sacrificed=((y<=0)&(ref>0)).sum(),losses=((y<0)&(ref>=0)).sum(),delta=(y-ref).sum()))
    pd.DataFrame(summary).to_csv(OUT/'books.csv',index=False)
    clean=te.dropna(subset=['net_r']).copy()
    clean.groupby(['side','phase']).agg(n=('net_r','size'),**{k:(k,'mean') for k in ['hit25','hit50','hit100','hit150','hit200','net_r','mfe','mae','persist','bracket_tp']}).to_csv(OUT/'states.csv')
    clean.groupby(['side','h4']).agg(n=('net_r','size'),direction=('direction','mean'),net_r=('net_r','mean')).to_csv(OUT/'h4.csv')
    trans=df.sort_values('bound').groupby(['symbol','side']);z=df.sort_values('bound').copy();z['next']=trans.phase.shift(-1);z['next_time']=trans.bound.shift(-1)
    z=z[z.next_time==z.bound+60*M];pd.crosstab(z.phase,z.next,normalize='index').to_csv(OUT/'transitions.csv')

if __name__=='__main__':study()

