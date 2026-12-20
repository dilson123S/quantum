"""Causal inputs shared by bounded market-window research and advisory inference."""
import numpy as np
import pandas as pd
from .router import resample

HORIZONS = (1,5,15,30,60,120)
SEED = 2710
VERSION = 'entry-direction-v1'


def structure(b):
    """A two-sided pivot at i becomes known only at the close of bar i+2."""
    c,h,l,o=b.close,b.high,b.low,b.open
    tr=pd.concat([h-l,(h-c.shift()).abs(),(l-c.shift()).abs()],axis=1).max(axis=1)
    atr=tr.rolling(16).mean().replace(0,np.nan)
    high=h.shift(2).where((h.shift(2)>h.shift(3)) & (h.shift(2)>h.shift(4)) &
                           (h.shift(2)>=h.shift()) & (h.shift(2)>=h))
    low=l.shift(2).where((l.shift(2)<l.shift(3)) & (l.shift(2)<l.shift(4)) &
                         (l.shift(2)<=l.shift()) & (l.shift(2)<=l))
    ph,pl=high.ffill(),low.ffill()
    hh=np.sign(high.dropna().diff()).reindex(c.index).ffill(limit=24)
    hl=np.sign(low.dropna().diff()).reindex(c.index).ffill(limit=24)
    state=((hh+hl)/2).where(hh.notna() & hl.notna())
    prior_hi,prior_lo=ph.shift(),pl.shift()
    bos=(c>prior_hi).astype(float)-(c<prior_lo).astype(float)
    idx=pd.Series(np.arange(len(c)),index=c.index)
    velocity=c.diff(3)/(3*atr)
    span=(h-l).replace(0,np.nan); top=h.shift().rolling(20).max();bottom=l.shift().rolling(20).min()
    result=pd.DataFrame(dict(atr=atr,hh=hh,hl=hl,state=state,struct_age=idx-idx.where(state.ne(state.shift())).ffill(),
        pivot_hi=(ph-c)/atr,pivot_lo=(c-pl)/atr,bos=bos,choch=bos.where(bos*state.shift()<0,0),
        bos_atr=np.where(bos>0,(c-prior_hi)/atr,np.where(bos<0,(c-prior_lo)/atr,0)),
        break_run=bos.groupby(bos.ne(bos.shift()).cumsum()).cumcount().add(1)*bos,
        reclaim=((c>prior_lo)&(c.shift()<=prior_lo)).astype(int)-((c<prior_hi)&(c.shift()>=prior_hi)).astype(int),
        rejection=((l<=prior_lo)&(c>prior_lo)).astype(int)-((h>=prior_hi)&(c<prior_hi)).astype(int),
        failed=bos.shift().where((bos.shift()!=0)&(bos==0),0),depth_up=(top-c)/atr,depth_down=(c-bottom)/atr,
        range_pos=(c-bottom)/(top-bottom).replace(0,np.nan), body=(c-o)/atr,upper=(h-np.maximum(o,c))/span,
        lower=(np.minimum(o,c)-l)/span,close_pos=(c-l)/span,body_range=(c-o)/span,
        overlap=(np.minimum(h,h.shift())-np.maximum(l,l.shift())).clip(lower=0)/span,
        expansion=tr/atr,vol_regime=atr/atr.shift().rolling(24).median(),
        up_fraction=(c.diff()>0).rolling(8).mean(),serial=c.diff().rolling(12).corr(c.diff().shift()),
        close_run=np.sign(c.diff()).groupby(np.sign(c.diff()).ne(np.sign(c.diff().shift())).cumsum()).cumcount().add(1)*np.sign(c.diff()),
        hh_fraction=(h.diff()>0).rolling(8).mean(),hl_fraction=(l.diff()>0).rolling(8).mean()),index=c.index)
    for k in (1,3,5,8,12,20):
        v=c.diff(k)/(k*atr)
        result[f'v{k}']=v;result[f'a{k}']=v.diff()
        result[f'er{k}']=c.diff(k).abs()/c.diff().abs().rolling(k).sum().replace(0,np.nan)
    weights=np.arange(5)-2
    slope=c.rolling(5).apply(lambda a:a@weights,raw=True)/(10*atr)
    result['slope']=slope;result['slope_change']=slope.diff()
    # Mutually exclusive descriptive states, never used to veto an order.
    result['phase']=np.select([state.isna(),result.failed.ne(0),result.vol_regime.lt(.70),
        bos.ne(0),result.range_pos.sub(.5).abs().gt(.65),velocity.mul(velocity.shift()).lt(0)&state.mul(velocity).gt(0),
        state.mul(velocity).lt(0),velocity.abs().gt(.2)&velocity.abs().diff().gt(.05),
        velocity.abs().gt(.2)&velocity.abs().diff().lt(-.05),result.er8.gt(.55)&velocity.abs().shift().lt(.07),
        result.er8.gt(.50),result.er8.lt(.25)],list(range(12)),default=12)
    return result


def feature_frames(raw):
    returns=pd.concat({s:r.close.pct_change(fill_method=None) for s,r in raw.items()},axis=1)
    result={}
    for s,r in raw.items():
        native=resample(r,5);base=structure(native)
        idx=base.index
        for tf in (15,30,60,240):
            higher=structure(resample(r,tf))
            fields=['state','v3','a3','er8','phase','pivot_hi','pivot_lo','struct_age','bos','depth_up','depth_down']
            align=higher[fields].reindex(idx,method='ffill',tolerance=pd.Timedelta(minutes=tf))
            base=base.join(align.add_prefix(f't{tf}_'))
            base[f't{tf}_conflict']=np.sign(base.v3)*np.sign(align.v3)
        # Input timestamps index the bar OPEN. Shift to availability at the close.
        ret=returns.copy();ret.index=ret.index+pd.Timedelta(minutes=5)
        own=ret[s];btc=ret['BTCUSD']
        beta=own.rolling(48).cov(btc)/btc.rolling(48).var().replace(0,np.nan)
        base['cross_beta']=beta;base['cross_residual']=own-beta.shift()*btc
        for sym in raw:
            oth=ret[sym]; sd=oth.rolling(24).std().replace(0,np.nan)
            base[f'cross_{sym}_z']=oth.rolling(3).sum()/sd
            base[f'cross_{sym}_lag']=oth.shift()/sd
            base[f'cross_{sym}_relative']=own.rolling(3).sum()/own.rolling(24).std().replace(0,np.nan)-base[f'cross_{sym}_z']
            base[f'cross_{sym}_corr']=own.rolling(48).corr(oth)
            base[f'cross_{sym}_lead']=own.rolling(48).corr(oth.shift())-oth.rolling(48).corr(own.shift())
        result[s]=base.replace([np.inf,-np.inf],np.nan)
    return result


def pressure(ticks, anchor):
    t,b,a=ticks
    left,right=np.searchsorted(t,[anchor-60000,anchor])
    t,b,a=t[left:right],b[left:right],a[left:right]
    if len(t)<2 or anchor-t[-1]>15000 or t[0]-(anchor-60000)>15000:return {}
    mid=(a+b)/2;d=np.diff(mid);scale=max(np.median(a-b),1e-10)
    return dict(micro_rate=len(t)/60,micro_imbalance=np.sign(d).mean(),micro_persist=(d[1:]*d[:-1]>0).mean() if len(d)>1 else 0.,
                micro_bid=(b[-1]-b[0])/scale,micro_ask=(a[-1]-a[0])/scale,
                micro_spread=((a[-1]-b[-1])-(a[0]-b[0]))/scale,micro_mid=(mid[-1]-mid[0])/scale)


def path_labels(tape,start,minutes,atr,point):
    t,b,a=tape
    i,j=np.searchsorted(t,[start,start+minutes*60000])
    if j>=len(t) or i>=j or t[i]-start>10000 or t[j]-start-minutes*60000>10000:return None
    t,b,a=t[i:j+1],b[i:j+1],a[i:j+1]
    if np.diff(t).max()>60000:return None
    mid=(a+b)/2;d=(mid-mid[0])/atr
    cost=mid[0]*.00015+2*point
    up=(b[-1]-a[0]-cost)/atr;down=(b[0]-a[-1]-cost)/atr
    y=dict(direction=1 if up>.05 else -1 if down>.05 else 0,return_mid=d[-1],long_net=up,short_net=down,
           mfe_up=max(0,d.max()),mae_up=max(0,-d.min()))
    for q in (.25,.5,1.):
        ix=np.flatnonzero(abs(d)>=q)
        y[f'barrier_{q}']=int(np.sign(d[ix[0]])) if len(ix) else 0
    for side in (1,-1):
        ix=np.flatnonzero(side*d>.05)
        y[f'sec_{side}']=(t[ix[0]]-t[0])/1000 if len(ix) else np.nan
    return y

