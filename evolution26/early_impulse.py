"""Frozen, virtual references for the early impulse experiment."""
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from .momentum_study import OUT as PRIOR
from .entry_direction import structure
from .router import resample

OUT=PRIOR.parent/'early_impulse_20261210'
RULES={'B':'stage2:first_symbol','C':'all:min_spread_r','D':'stage2:min_spread_r',
       'E':'stage2:max_min_room_median_mfe_R','G_adapt':'D_if_available_else_C'}
def policy_versions():
    content=Path(__file__).read_bytes()
    return {k:hashlib.sha256(content+v.encode()).hexdigest() for k,v in RULES.items()}

def select(menu):
    """menu indexed by unique symbol; canonical tie break is lexical."""
    m=menu.sort_index()
    s=m[m.stage==2]
    cheap=m.spread_r.idxmin()
    d=None if s.empty else s.spread_r.idxmin()
    # Positive pivot distance expressed in ATR, converted to R for comparison.
    e=s[(s.room>0)&(s.room_r>0)&(s.med_mfe>0)]
    value=np.minimum(e.room_r,e.med_mfe)
    return dict(B=None if s.empty else s.index[0],C=cheap,D=d,
                E=None if e.empty else value.idxmax(),G_adapt=d or cheap)

def states(raw):
    b=resample(raw,5);z=structure(b);side=np.sign(z.v3)
    speed=side*z.v3;acc=side*z.a3
    prior=z.expansion.shift().rolling(3).mean()
    opposite=np.where(side>0,z.upper,z.lower)
    wick=pd.Series(opposite,index=b.index)
    expanding=(z.expansion>prior)&(acc>0)
    continuation=side*z.v12>0
    early=(~continuation)&(side*z.v1>0)&expanding&(z.er3>z.er3.shift())&(prior<1)
    phase=np.select([(side*z.failed>0)&(acc<0),early,expanding&(side*z.bos>0)&(speed>.35),
                    expanding,continuation&(side*z.v1<0),continuation&(acc<0),
                    continuation,prior<1],['exhaust','birth','late','accelerate','pullback','decelerate','continue','compress'],default='other')
    return pd.DataFrame(dict(side=side,phase=phase,prior_compression=prior,expansion=z.expansion,
        acceleration=acc,velocity=speed,efficiency=z.er3,persistence=side*z.close_run,
        pressure_change=wick.diff(),breakout=side*z.bos,displacement=side*z.v3*3,atr=z.atr,
        continuation=continuation,early=early,previous=pd.Series(phase,index=b.index).shift()),index=b.index)

from functools import lru_cache

@lru_cache(maxsize=1)
def market_frame(bound):
    from .feed import CRYPTOS,bars,mt,dt,DAY
    result={}
    for symbol in CRYPTOS:
        raw=bars(symbol,mt.TIMEFRAME_M5,dt(bound-2*DAY),dt(bound-1))
        if len(raw)<64:continue
        f=states(raw)
        if len(f) and f.index[-1]==dt(bound):result[symbol]=f.iloc[-1]
    return result

def early_cycle(c,bound,at):
    from .feed import now,mt,FEE_RATE
    from .alpha_discovery import SPEC
    from .pricing import settlement
    c.execute("""create table if not exists early_episodes(symbol text,bound integer,seal integer,plan text,
        arms text,completed integer,primary key(symbol,bound))""")
    frames=market_frame(bound) if bound<=at<bound+170000 else {}
    for sym,r in frames.items():
        if not r.early or r.previous=='birth':continue
        s=int(r.side)
        if c.execute('select 1 from early_episodes where symbol=? and bound between ? and ? and json_extract(plan,\'$.side\')=?',(sym,bound-1799999,bound,s)).fetchone():continue
        ref=c.execute('select seal,plan from alpha_seals where bound=? and symbol=? and side=? and seal<=?',(bound,sym,s,at)).fetchone()
        if not ref:continue
        p=json.loads(ref[1]);seal=now()
        if seal>=bound+170000:continue
        plan=dict(version=policy_versions()['B'],side=s,prior=r.previous,phase=r.phase,
            context={k:float(r[k]) for k in ('prior_compression','expansion','acceleration','velocity','efficiency','persistence','pressure_change','breakout','displacement','atr')},
            reference=p,deadline=seal+1800000)
        c.execute('insert or ignore into early_episodes values(?,?,?,?,?,null)',(sym,bound,seal,json.dumps(plan),json.dumps({})))
    for sym,start,seal,body,arms0 in c.execute('select symbol,bound,seal,plan,arms from early_episodes where completed is null').fetchall():
        p=json.loads(body);arms=json.loads(arms0);g=p['reference']['geometry'];side=p['side'];sp=SPEC[sym];end=p['deadline']
        names=('early','original','structure','better')
        q=mt.symbol_info_tick(sym);seen=now()
        if q and seal<=q.time_msc<=seen<end and seen-q.time_msc<=10000 and 0<q.bid<=q.ask:
            live=frames.get(sym);mark=q.bid if side==1 else q.ask
            tick=sp['trade_tick_size'];pt=sp['point'];px=(q.ask if side==1 else q.bid)+side*pt
            guard=max(tick,pt*sp['trade_stops_level'])
            path=c.execute('select broker,bid,ask from alpha_direct where symbol=? and broker>? and broker<=? order by broker,receipt',(sym,seal,q.time_msc)).fetchall()
            t,b,a=np.asarray([(seal,p['reference']['bid'],p['reference']['ask']),*path,(q.time_msc,q.bid,q.ask)]).T
            marks=b if side==1 else a
            valid=np.diff(t).max()<=15000 and np.all(side*(marks-g['stop'])>0) and np.all(side*(g['target']-marks)>0)
            trigger=dict(early=seen<=seal+30000,original=live is not None and live.side==side and live.continuation,
                         structure=live is not None and live.side==side and live.breakout>0,
                         better=p['context']['pressure_change']>=0 and side*(px-g['entry'])<=-.10*p['reference']['risk'])
            for name in names:
                arm=arms.setdefault(name,{})
                if not valid or min((mark-g['stop'])*side,(g['target']-mark)*side)<guard:continue
                if 'seal' not in arm:
                    if trigger[name]:arm['seal']=now()
                elif 'fill' not in arm and q.time_msc>arm['seal'] and (name!='better' or trigger[name]):
                    arm['fill']=dict(broker=q.time_msc,receipt=seen,entry=px,mid=(q.ask+q.bid)/2,bid=q.bid,ask=q.ask)
        completed=None
        if at>end+15000:
            completed=at
            begin=p['reference']['geometry']['entry']
            ticks=c.execute('select broker,bid,ask from alpha_direct where symbol=? and broker>? and broker<=? order by broker,receipt',(sym,seal,end+15000)).fetchall()
            overall=np.asarray([seal,*[q[0] for q in ticks]])
            covered=overall[-1]>=end and np.diff(overall).max()<=15000
            for name in names:
                arm=arms.setdefault(name,{});f=arm.get('fill')
                if not f:
                    arm['state']='unfilled' if covered else 'gap';continue
                rows=[q for q in ticks if q[0]>f['broker']]
                arm['state']='gap'
                if not rows:continue
                t,b,a=np.asarray(rows).T
                gaps=np.flatnonzero(np.diff(np.r_[f['broker'],t])>15000)
                n=gaps[0] if len(gaps) else len(t)
                unit=(abs(f['entry']-g['stop'])+2*sp['point']+f['entry']*FEE_RATE)*sp['trade_contract_size']
                leg=settlement(dict(g,entry=f['entry'],mid=f['mid'],fee=f['entry']*sp['trade_contract_size']*FEE_RATE),t[:n],b[:n],a[:n],end,sp,1)
                if leg:
                    arm.update(state='sampled_direct',outcome=leg,net_r=leg['net']/unit)
        if completed or json.dumps(arms)!=arms0:
            c.execute('update early_episodes set arms=?,completed=? where symbol=? and bound=?',(json.dumps(arms),completed,sym,start))
