"""Closed-bar opportunity mechanisms. Research and advisory use only."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from .feed import ROOT,CRYPTOS,DAY,dt
from .router import resample,events
from .pricing import bracket,settlement
from .direction_portfolio import tape_day,PRIORITY
from .entry_direction import structure

OUT=ROOT/'evolution23/results/reports/alpha_20261210'
M=60000
HS=(1,3,5,15,30,60,120)
QS=(.1,.25,.5,1.)
NAMES=('impulse','continuation','reversal','breakout','resumption')
COLS=['v','acc','eff','body','room','compression','activity','depth','relative','state','spread_r']
SPEC=json.loads((OUT.parent/'reingenieria_20261210/specs.json').read_text())

def sequence(raw):
    b=resample(raw,5);z=structure(b)
    z['price']=b.close;z['lo']=b.low.rolling(4).min();z['hi']=b.high.rolling(4).max()
    z['activity']=b.tick_volume/b.tick_volume.shift().rolling(24).median()
    z['compression']=z.expansion.shift().rolling(3).mean()
    for side in (-1,1):
        st=0;anchor=peak=0;last=None;states=[]
        for r in z.itertuples():
            price=side*r.price;v=side*r.v1
            if last is None or (r.Index-last).total_seconds()!=300:st=0
            last=r.Index
            if st in (0,6,7):
                if side*r.v5>.10 and r.er5>.45:
                    st=1;anchor=price-5*side*r.v5*r.atr;peak=price
                else:st=0
            elif price<anchor:st=7
            elif price-peak>1.5*r.atr:st=6
            elif st==1 and v<0:st=2
            elif st in (2,3) and v<=0 and side*r.a1>0:st=3
            elif st in (2,3) and v>0:st=4
            elif st==4 and v>0:st=5
            elif st in (4,5) and v<0:st=2
            peak=max(peak,price);states.append(st)
        z['s'+str(side)]=states
    return z

def inputs(r,side,spread_r,relative):
    st=int(r['s'+str(side)])
    x=dict(v=side*r.v3,acc=side*r.a3,eff=r.er5,body=side*r.body,room=r.pivot_hi if side==1 else r.pivot_lo,
        compression=r.compression,activity=r.activity,depth=r.depth_up if side==1 else r.depth_down,
        relative=side*relative,state=st,spread_r=spread_r)
    menu=dict(impulse=r.compression<1 and side*r.a3>0 and side*r.v1>0,
        continuation=side*r.v12>0 and side*r.v3>0,reversal=side*r.v12<0 and side*r.v3>0 and side*(r.reclaim+r.rejection)>0,
        breakout=side*r.bos>0,resumption=st in (3,4,5))
    return x,menu

def barrier(t,move,q):
    up=np.flatnonzero(move>=q);dn=np.flatnonzero(move<=-q)
    if not len(up) and not len(dn):return 0
    if len(up) and len(dn) and t[up[0]]==t[dn[0]]:return 2
    return 1 if len(up) and (not len(dn) or up[0]<dn[0]) else -1

def dataset():
    raw={s:pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl') for s in CRYPTOS}
    frames={s:sequence(r) for s,r in raw.items()}
    peer=pd.concat([f.v3 for f in frames.values()],axis=1).mean(axis=1)
    data=[];labels=[];trans=[]
    for s,z in frames.items():
        sp=SPEC[s];ev=events(raw[s],s,raw['BTCUSD'])
        menus={int(b):list(v.sort_values('arm').to_dict('records')) for b,v in ev.groupby('ms')}
        for side in (-1,1):
            col='s'+str(side);changes=z.loc[z[col].ne(z[col].shift()),[col,'price','v1','a1','er5','atr']].copy()
            changes.columns=['state','price','v1','a1','er5','atr'];changes['symbol']=s;changes['side']=side;trans.append(changes)
        for day in pd.date_range('2026-10-09','2026-12-01',tz='UTC'):
            base=int(day.timestamp()*1000);t,b,a=tape_day(s,base)
            for offset in range(30,18*60,30):
                bound=base+offset*M;stamp=dt(bound)
                if stamp not in z.index:continue
                r=z.loc[stamp];i=np.searchsorted(t,bound+15000)
                if i>=len(t) or t[i]-bound>25000 or not np.isfinite(r.atr):continue
                for side in (1,-1):
                    dist=max(1.25*r.atr,r.price-r.lo if side==1 else r.hi-r.price)
                    g=bracket(dict(side=side,dist=dist),b[i],a[i],sp,1)
                    if not g:continue
                    rp=abs(g['entry']-g['stop']);x,menu=inputs(r,side,(a[i]-b[i])/rp,r.v3-peer.at[stamp])
                    signal=sorted(menus.get(bound,[]),key=lambda u:PRIORITY.get(u['arm'],(999,999)))
                    row=dict(symbol=s,bound=bound,side=side,entry_ms=t[i],entry=g['entry'],unit=g['unit'],risk_price=rp,
                        original=bool(signal and signal[0]['side']==side),pullback=any(q['strategy']=='pullback' and q['side']==side for q in signal),
                        dynamic=bool(side*r.v12>0 and side*(r.v3-r.a3)<=0 and side*r.v3>0 and side*r.v1>0),**x,**menu)
                    for k in (1,3,5,10,15,30):
                        l,e=np.searchsorted(t,[bound-k*M,bound])
                        row['prior_'+str(k)]=side*((a[e-1]+b[e-1])-(a[l]+b[l]))/2/r.atr if l<e and t[l]-bound+k*M<10000 and bound-t[e-1]<10000 else np.nan
                    for h in HS:
                        end=t[i]+h*M;j=np.searchsorted(t,end)
                        L=dict(symbol=s,bound=bound,side=side,h=h,status='gap')
                        if j<len(t) and t[j]-end<=10000 and np.diff(t[i:j+1]).max()<=M:
                            times=t[i:j+1];mid=(b[i:j+1]+a[i:j+1])/2;d=side*(mid-mid[0])/rp
                            mark=b[i:j+1] if side>0 else a[i:j+1]
                            liq=(side*(mark-g['entry'])-sp['point']-g['fee']/sp['trade_contract_size'])/rp
                            leg=settlement(g,times,b[i:j+1],a[i:j+1],end,sp,1)
                            L.update(status='covered',direction=d[-1]>0,mfe=max(0,liq.max()),mae=min(0,liq.min()),net=leg['net'],reason=leg['reason'])
                            hit=np.flatnonzero(liq>0);L['first_sec']=(times[hit[0]]-t[i])/1000 if len(hit) else None
                            for q in QS:
                                for name,v in [('mid',d),('net',liq)]:L[name+str(q)]=barrier(times,v,q)
                            if h==30:
                                row.update(net=leg['net'],end=leg['end'],y=L['net0.25'],positive5=None,reason=leg['reason'])
                                row['class']=('failed_break' if menu['breakout'] else 'insufficient') if leg['net']<=0 else next((k for k in ('breakout','resumption','reversal','impulse','continuation') if menu[k]),'other_favorable')
                        labels.append(L)
                    data.append(row)
        print(s,len(data),flush=True)
    pd.DataFrame(data).to_pickle(OUT/'market.pkl');pd.DataFrame(labels).to_pickle(OUT/'barriers.pkl');pd.concat(trans).to_csv(OUT/'transitions.csv')

if __name__=='__main__':dataset()
