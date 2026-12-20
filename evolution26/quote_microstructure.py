"""Causal Deriv quote features and read-only external observations for the shadow observer."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import requests

from .feed import CRYPTOS, dt, mt, now
from .continuation_precision import OUT as PREVIOUS, context
from .precision_advisory import causal_frame, policy_version

OUT = PREVIOUS.parent / 'microstructure_20261210'
WINDOWS = (5, 15, 30, 60, 180, 300)
pool = ThreadPoolExecutor(max_workers=1)
pending = None
last_poll = 0
rotation = 0


def measurements(t, bid, ask, cutoff, side):
    """Use last known quote as boundary condition. Missing intervals stay missing."""
    end = t.searchsorted(cutoff, side='right')
    result = {}
    for seconds in WINDOWS:
        start = cutoff - seconds * 1000
        i = t.searchsorted(start, side='right') - 1
        prefix = f'q{seconds}_'
        def put(**values):
            result.update({prefix + k: float(v) for k, v in values.items()})
        if i < 0 or end <= i:
            put(missing=1)
            continue
        stamps = t[i:end]
        b, a = bid[i:end], ask[i:end]
        n = len(b)-1
        age = cutoff-stamps[-1]
        gaps = np.diff(np.r_[start, stamps[1:], cutoff])
        put(missing=0, stale=age>10000, gap=max(gaps)>15000 or start-stamps[0]>15000, silent=n==0, age=age/1000)
        if age>10000 or start-stamps[0]>15000 or max(gaps)>15000 or np.any((b<=0)|(a<b)):
            continue
        mid=(a+b)/2
        unit=mid[0]/10000
        d=np.diff(mid)*side/unit
        path=(mid-mid[0])*side/unit
        spread=(a-b)/unit
        moving=d[d!=0]
        half=stamps.searchsorted(start+seconds*500,side='right')-1
        peak=np.maximum.accumulate(path)
        put(rate=n/seconds,up=(d>0).sum()/seconds,down=(d<0).sum()/seconds,
            move=path[-1],speed=path[-1]/seconds,accel=(path[-1]-2*path[max(0,half)])/seconds,
            persist=(np.mean(np.sign(moving[1:])==np.sign(moving[:-1])) if len(moving)>1 else 0),
            bid_move=side*(b[-1]-b[0])/unit,ask_move=side*(a[-1]-a[0])/unit,
            width=spread[-1],width_change=spread[-1]-spread[0],recovery=path[-1]-min(path),
            revisits=np.count_nonzero((path[1:]<0)&(path[:-1]>=0)),
            concentration=max(abs(d),default=0)/max(sum(abs(d)),1e-8),
            interval=(np.mean(np.diff(stamps[1:]))/1000 if n>1 else np.nan),
            rv=np.sqrt(d@d),drawback=peak[-1]-path[-1],
            reversal=(path[max(0,half)]*(path[-1]-path[max(0,half)])<0))
    return result


def external(symbol):
    coin=symbol[:-3]
    swap='https://www.okx.com/api/v5/'
    inst=coin+'-USDT-SWAP'
    routes={'trades':swap+'market/trades?limit=100&instId='+coin+'-USDT','depth':swap+'market/books?sz=10&instId='+coin+'-USDT',
            'oi':swap+'public/open-interest?instType=SWAP&instId='+inst,
            'funding':swap+'public/funding-rate?instId='+inst,'perp':swap+'market/ticker?instId='+inst}
    rows=[]
    for source,url in routes.items():
        start=now()
        try:
            resp=requests.get(url,timeout=(2,4));resp.raise_for_status();data=resp.json();received=now()
            if source=='trades':
                trades=data['data'];event=max(int(x['ts']) for x in trades)
                value={'trades':[[x['tradeId'],x['ts'],x['side'],x['sz'],x['px']] for x in trades],
                       'aggressive_buy':sum(float(x['sz']) for x in trades if x['side']=='buy'),
                       'aggressive_sell':sum(float(x['sz']) for x in trades if x['side']=='sell')}
            elif source=='depth':
                snap=data['data'][0];event=int(snap['ts'])
                b,a=snap['bids'],snap['asks']
                value={'bid':float(b[0][0]),'ask':float(a[0][0]),'bid_size10':sum(float(x[1]) for x in b),
                       'ask_size10':sum(float(x[1]) for x in a),'sequence':snap.get('seqId')}
            else:
                x=data['data'][0];event=int(x['ts'])
                value={k:x[k] for k in {'oi':['oi','oiCcy','oiUsd'],'funding':['fundingRate','fundingTime'],'perp':['bidPx','askPx','last']}[source]}
            status='ok' if event<=received and received-event<= (120000 if source in ('oi','funding') else 10000) else 'source_time_unusable'
        except Exception as exc:
            received=now();event=None;value={'error':str(exc)[:220]};status='unavailable'
        rows.append((symbol,source,start,received,event,status,json.dumps(value)))
    return rows


def collect(c):
    global pending,last_poll,rotation
    c.execute('create table if not exists micro_external(symbol,source,requested,received,event,status,value,primary key(symbol,source,received))')
    if pending is not None and pending.done():
        c.executemany('insert or ignore into micro_external values(?,?,?,?,?,?,?)',pending.result())
        pending=None
    if pending is None and now()-last_poll>=15000:
        last_poll=now();pending=pool.submit(external,CRYPTOS[rotation%len(CRYPTOS)]);rotation+=1


@lru_cache(maxsize=1)
def frozen():
    file=OUT/'m1.joblib'
    digest=hashlib.sha256(file.read_bytes()).hexdigest()
    if digest!=(OUT/'m1.sha256').read_text().strip():raise ValueError('M1 hash')
    version=hashlib.sha256(digest.encode()+Path(__file__).read_bytes()).hexdigest()
    return version,joblib.load(file)

def scenario(x,side):
    """Pre-entry working hypothesis, expressed relative to the candidate direction."""
    if x['failed']>0:return 'ruptura_fallida'
    if x['choch']>0 and x['reclaim']>0:return 'reversion_estructural'
    if x['bos']>0 and x['break_run']>=2:return 'ruptura_sostenida'
    if x['state']<0 and x['v3']>0:return 'rebote_temporal'
    if x['v12']>0 and x['a3']<0 and x['v3']<=0:return 'agotamiento'
    if x['state']>0 and x['v3']>0:return 'continuacion_alcista' if side==1 else 'continuacion_bajista'
    if x['state']==0 and abs(x['v3'])<.15:return 'consolidacion'
    return 'indeterminado'


def observe(c,bound):
    collect(c)
    if not (OUT/'m1.sha256').exists():return
    digest,pack=frozen();ver='precision:micro:'+digest
    if now()>bound+145000 or c.execute('select 1 from scenario_menus where version=? and bound=?',(ver,bound)).fetchone():return
    row=c.execute('select seal,plan from scenario_menus where version=? and bound=?',(policy_version(),bound)).fetchone()
    if not row:return
    plan=json.loads(row[1]);pre=plan['forecasts'];frames=causal_frame(bound);features={};xs=[];keys=[]
    for key,p in pre.items():
        s=p['symbol'];raw=mt.copy_ticks_range(s,dt(bound-320000),dt(bound),mt.COPY_TICKS_ALL)
        if raw is None or not len(raw):return
        side=p['side'];q=mt.symbol_info_tick(s);sp=mt.symbol_info(s);t=now()
        if not q or not 0<=t-q.time_msc<=10000 or not 0<q.bid<=q.ask:return
        g=p['geometry'];entry=(q.ask if side==1 else q.bid)+side*sp.point;mark=q.bid if side==1 else q.ask
        if min(side*(mark-g['stop']),side*(g['target']-mark))<max(sp.trade_tick_size,sp.point*sp.trade_stops_level):return
        p.update(broker=q.time_msc,bid=q.bid,ask=q.ask,risk=abs(entry-g['stop']));g.update(entry=entry,mid=(q.bid+q.ask)/2)
        p['context']['spread_r']=(q.ask-q.bid)/p['risk']
        m=measurements(raw['time_msc'],raw['bid'],raw['ask'],bound,side)
        x=context(*frames[s],side,p['risk'],p['context']['spread_r']);x.update(m)
        xs.append(x);keys.append(key)
        features[key]={k:v for k,v in m.items() if np.isfinite(v)}
    if not keys:return
    X=pd.DataFrame(xs).reindex(columns=pack['cols'])
    predictions={k:{'scenario':scenario(x,pre[k]['side']),
                    'training_domain':bool(pre[k]['menu']['continuation'])} for k,x in zip(keys,xs)}
    for y,model in pack['models'].items():
        scores=model.predict_proba(X)[:,1] if hasattr(model,'predict_proba') else model.predict(X)
        for k,v in zip(keys,scores):predictions[k][y]=float(v)
    candidates=[k for k in keys if pre[k]['menu']['continuation']]
    picks={k:plan['picks'].get(k) for k in ('A','B','D','F','K2')}
    picks['M1']=max(candidates,key=lambda k:predictions[k]['q25'])+'/immediate' if candidates else None
    seal=now()
    if seal>=bound+150000 or any(seal-p['broker']>10000 for p in pre.values()):return
    ext={s:{src:ts for src,ts in c.execute('select source,max(received) from micro_external where symbol=? and received<=? and status=? group by source',(s,seal,'ok'))} for s in CRYPTOS}
    plan.update(model=ver,picks=picks,reference_seal=row[0],microstructure=dict(features=features,predictions=predictions,external_receipts=ext))
    arms={v:{'trigger':seal} for v in set(picks.values()) if v}
    c.execute('insert or ignore into scenario_menus values(?,?,?,?,?,null)',(ver,bound,seal,json.dumps(plan,allow_nan=False),json.dumps(arms)))
