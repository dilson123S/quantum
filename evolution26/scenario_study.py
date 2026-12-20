"""Scenario study on existing quote archives. Everything here is virtual."""
import hashlib,json
from pathlib import Path
from functools import lru_cache
import numpy as np
import pandas as pd
from .alpha_discovery import SPEC,COLS,M,DAY,ROOT,CRYPTOS,sequence
from .early_impulse import states
from .momentum_study import features
from .direction_portfolio import tape_day
from .pricing import bracket,settlement
from .alpha_fit import epoch

OUT=ROOT/'evolution23/results/reports/scenarios_20261210'
HS=(5,15,30,60)
CLASSES=('continuation','dip_resume','failed_break','reversal','range','late_exhaust')
KEY=['bound','symbol','side']
XCOL=COLS+['stage','age','distance','er3','correlation','early','rejection','bos']
ARMS=('immediate','confirm','better')
FOLDS=[('2026-10-23','2026-10-28','2026-11-05'),('2026-11-12','2026-11-18','2026-12-02')]

def pack(r,side,risk,spread,peer,f,birth):
    from .alpha_discovery import inputs
    x,menu=inputs(r,side,spread/risk,r.v3-peer)
    x.update(stage=int(f.stage) if f.side==side else 0,age=f.age,distance=f.distance*side*f.side,er3=f.er3,
             correlation=f.correlation,early=int(birth.early and birth.side==side and birth.previous!='birth'),
             rejection=side*r.rejection,bos=side*r.bos)
    return x,menu

def family(x,menu):
    if menu['reversal']:return 'reversal'
    if menu['breakout']:return 'breakout'
    if menu['resumption'] and x['v']>0:return 'resumption'
    if x['early']:return 'birth'
    if menu['continuation']:return 'continuation'
    if x['compression']<1 and x['eff']<.3 and x['rejection']>0:return 'mean_reversion'
    if menu['impulse']:return 'impulse'
    return None

def classify(move,breakout,stage):
    final=move[-1];lo=move.min();hi=move.max()
    if breakout and final<=-.25:return 'failed_break'
    if stage>=4 and hi>=.25 and final<=.05:return 'late_exhaust'
    if final<=-.35:return 'reversal'
    if final>=.25 and lo<=-.25 and np.argmax(move)>=np.argmin(move):return 'dip_resume'
    if final>=.25:return 'continuation'
    return 'range'

def trigger(arm,moves,improvement):
    if arm=='immediate':return np.ones(len(moves),bool)
    if arm=='confirm':return (moves>=.12)&(np.minimum.accumulate(moves)<=.02)
    return improvement>=.10

def simulate(t,b,a,g,sp,expiry,arm,seal_price,risk):
    side=g['side'];point=sp['point'];entry=(a if side>0 else b)+side*point;mark=b if side>0 else a
    moves=side*((a+b)/2-g['mid'])/risk
    ok=trigger(arm,moves,side*(seal_price-entry)/risk)
    hit=np.flatnonzero(ok & (t<=t[0]+120000)); idx=np.searchsorted(t,t[hit[0]],'right') if len(hit) else len(t)
    if idx>=len(t) or t[idx]-t[hit[0]]>10000 or t[idx]>t[0]+120000:return None
    px=entry[idx];guard=max(sp['trade_tick_size'],point*sp['trade_stops_level'])
    if min((side*(mark[:idx+1]-g['stop'])).min(),(side*(g['target']-mark[:idx+1])).min())<=0:return None
    if min(side*(mark[idx]-g['stop']),side*(g['target']-mark[idx]))<guard or (arm=='better' and side*(seal_price-px)<.10*risk):return None
    geo=dict(g,entry=px,mid=(a[idx]+b[idx])/2,fee=px*sp['trade_contract_size']*.00015)
    leg=settlement(geo,t[idx:],b[idx:],a[idx:],expiry,sp,1)
    if not leg:return None
    unit=(abs(px-g['stop'])+2*point+px*.00015)*sp['trade_contract_size']
    return (t[idx],px,unit,leg['end'],leg['net'])

def build():
    OUT.mkdir(exist_ok=True)
    raw={s:pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl') for s in CRYPTOS}
    seq={s:sequence(v) for s,v in raw.items()};mf=features(raw);birth={s:states(v) for s,v in raw.items()}
    peer=pd.concat([v.v3 for v in seq.values()],axis=1).mean(axis=1)
    common=set();signals={};birth_keys=set()
    for sym,f in birth.items():
        last={}
        for ix,r in f[f.early & f.previous.ne('birth')].iterrows():
            stamp=ix.value//10**6
            if stamp%DAY<30*M or stamp%DAY>18*60*M or stamp<last.get(r.side,0):continue
            last[r.side]=stamp+30*M;common.add(stamp);birth_keys.add((sym,stamp,r.side))
    for s in CRYPTOS:
        signals[s]={ix.value//10**6:(r,mf[s].loc[ix],birth[s].loc[ix],peer.loc[ix]) for ix,r in seq[s].iterrows() if (ix.value//10**6 in common or ix.minute in (0,30)) and ix in mf[s].index}
    rows=[];labels=[];paths=[]
    for s in CRYPTOS:
        sp=SPEC[s]
        for stamp,(r,f,z,other) in signals[s].items():
            if not epoch('2026-10-09')<=stamp<epoch('2026-12-02') or not 30*M<=stamp%DAY<=18*60*M or not np.isfinite(r.atr):continue
            t,b,a=tape_day(s,stamp//DAY*DAY);i=np.searchsorted(t,stamp+15000)
            if i>=len(t) or t[i]>stamp+25000:continue
            for side in (-1,1):
                g=bracket(dict(side=side,dist=max(1.25*r.atr,r.price-r.lo if side>0 else r.hi-r.price)),b[i],a[i],sp,1)
                if not g:continue
                risk=abs(g['entry']-g['stop']);x,menu=pack(r,side,risk,a[i]-b[i],other,f,z)
                x['early']=int((s,stamp,side) in birth_keys)
                base=dict(symbol=s,bound=stamp,side=side);fam=family(x,menu)
                rows.append(dict(base,**x,**menu,family=fam,room_r=x['room']*r.atr/risk))
                for h in HS:
                    end=t[i]+h*M;j=np.searchsorted(t,end)
                    if j>=len(t) or t[j]>end+10000 or np.diff(t[i:j+1]).max()>60000:continue
                    ts=t[i:j+1];bb=b[i:j+1];aa=a[i:j+1];mid=(aa+bb)/2
                    move=side*(mid-mid[0])/risk;mark=bb if side==1 else aa
                    liq=(side*(mark-g['entry'])-sp['point']-g['fee']/sp['trade_contract_size'])/risk
                    leg=settlement(g,ts,bb,aa,end,sp,1);profit=np.flatnonzero(liq>0)
                    labels.append(dict(base,h=h,scenario=classify(move,menu['breakout'],x['stage']),direction=int(move[-1]>0),
                        mfe=max(0,liq.max()),mae=min(0,liq.min()),tp=int(leg['reason']=='TP'),pay=int(len(profit)>0),
                        seconds=(ts[profit[0]]-ts[0])/1000 if len(profit) else np.nan,net_r=leg['net']/g['unit']))
                    if h==30:
                        for arm in ARMS:
                            fill=simulate(ts,bb,aa,g,sp,end,arm,g['entry'],risk)
                            vals=fill or (None,None,None,None,0.)
                            paths.append(dict(base,arm=arm,filled=bool(fill),**dict(zip(('entry_ms','entry','unit','end','net'),vals))))
    for name,data in [('market',rows),('labels',labels),('paths',paths)]:
        pd.DataFrame(data).to_pickle(OUT/(name+'.pkl'))
if __name__=='__main__':build()
