"""Seal fresh account quotes in the existing observer. Virtual only."""
from functools import lru_cache
import hashlib,json
import joblib
import numpy as np
import pandas as pd
from .alpha_discovery import OUT,sequence,inputs,COLS,HS,QS,barrier
from .pricing import bracket
from .feed import CRYPTOS,DAY,dt,now,mt,bars
from .market_intelligence import STRATEGIC_SPEC

@lru_cache(maxsize=1)
def frozen(digest):
    path=OUT/'frozen.joblib'
    if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('alpha hash mismatch')
    return joblib.load(path)

def schema(c):
    c.execute("""create table if not exists alpha_scan(ver text,bound integer,symbol text,side integer,stamp integer,
      reason text,bid real,ask real,dist real,primary key(ver,bound,symbol,side))""")
    c.execute("""create table if not exists alpha_seals(ver text,bound integer,symbol text,side integer,broker integer,
      receipt integer,seal integer,plan text,primary key(ver,bound,symbol,side))""")
    c.execute("""create table if not exists alpha_direct(symbol text,broker integer,receipt integer,bid real,ask real,
      primary key(symbol,broker,receipt))""")
    c.execute("""create table if not exists alpha_labels(ver text,bound integer,symbol text,side integer,h integer,state text,
      available integer,body text,primary key(ver,bound,symbol,side,h))""")

def mature(c,ver,at):
    for h in HS:
        for bound,s,side,stamp,body in c.execute("""select bound,symbol,side,seal,plan from alpha_seals s where ver=? and
            seal+?<? and not exists(select 1 from alpha_labels l where l.ver=s.ver and l.bound=s.bound and
            l.symbol=s.symbol and l.side=s.side and l.h=?) order by bound limit 16""",(ver,h*60000+20000,at,h)).fetchall():
            p=json.loads(body);end=stamp+h*60000
            q=c.execute("select broker,bid,ask from alpha_direct where symbol=? and broker>=? and broker<=? order by broker,receipt",(s,stamp,end+15000)).fetchall()
            state='gap';result={}
            if q:
                t,b,a=np.asarray(q).T;j=np.searchsorted(t,end)
                if j<len(t) and np.diff(np.r_[stamp,t[:j+1]]).max()<=15000:
                    t,b,a=t[:j+1],b[:j+1],a[:j+1];r=p['risk'];g=p['geometry']
                    mark=b if side==1 else a
                    mid=side*((a+b)/2-g['mid'])/r
                    liq=(side*(mark-g['entry'])-p['fee_price']-p['point'])/r
                    hit=np.flatnonzero(((mark-g['stop'])*side<=0)|((mark-g['target'])*side>=0))
                    ix=hit[0] if len(hit) else j
                    state='sampled_direct';result=dict(net_r=float(liq[ix]),end_ms=int(t[ix]),reason='target' if len(hit) and (mark[ix]-g['target'])*side>=0 else 'stop' if len(hit) else 'horizon')
                    for k in QS:
                        result['mid'+str(k)]=barrier(t,mid,k);result['net'+str(k)]=barrier(t,liq,k)
            c.execute('insert or ignore into alpha_labels values(?,?,?,?,?,?,?,?)',(ver,bound,s,side,h,state,at,json.dumps(result)))

@lru_cache(maxsize=1)
def closed_features(bound):
    rows={}
    for s in CRYPTOS:
        raw=bars(s,mt.TIMEFRAME_M5,dt(bound-2*DAY),dt(bound-1))
        if raw.empty:raise ValueError('empty alpha bars '+s)
        f=sequence(raw)
        if f.empty or f.index[-1]!=dt(bound):raise ValueError('missing alpha close '+s)
        rows[s]=f.iloc[-1]
    return rows

def capture_direct(c):
    for s in CRYPTOS:
        q=mt.symbol_info_tick(s);received=now()
        if q and 0<=received-q.time_msc<10000 and 0<q.bid<=q.ask:
            c.execute("insert or ignore into alpha_direct select ?,?,?,?,? where not exists(select 1 from alpha_direct where symbol=? and broker=? and bid=? and ask=?)",
                (s,q.time_msc,received,q.bid,q.ask,s,q.time_msc,q.bid,q.ask))

def cycle(c,bound):
    ready=OUT/'frozen.sha256'
    if not ready.exists():return
    ver=ready.read_text().strip();models=frozen(ver);schema(c);at=now()
    capture_direct(c)
    if bound<=at<bound+150000 and c.execute('select count(*) from alpha_seals where ver=? and bound=?',(ver,bound)).fetchone()[0]<8:
        rows=closed_features(bound)
        peer=np.mean([r.v3 for r in rows.values()])
        for s,r in rows.items():
            sp=mt.symbol_info(s);q=mt.symbol_info_tick(s);received=now()
            if not sp or not q or not bound<=q.time_msc<=received or received-q.time_msc>10000 or not 0<q.bid<=q.ask:continue
            spec={k:getattr(sp,k) for k in STRATEGIC_SPEC}
            for side in (1,-1):
                if c.execute('select 1 from alpha_seals where ver=? and bound=? and symbol=? and side=?',(ver,bound,s,side)).fetchone():continue
                dist=max(1.25*r.atr,r.price-r.lo if side==1 else r.hi-r.price)
                g=bracket(dict(side=side,dist=dist),q.bid,q.ask,spec,1)
                if not g:
                    c.execute('insert or ignore into alpha_scan values(?,?,?,?,?,?,?,?,?)',
                        (ver,bound,s,side,received,'contract_geometry',q.bid,q.ask,dist))
                    continue
                risk=abs(g['entry']-g['stop']);x,menu=inputs(r,side,(q.ask-q.bid)/risk,r.v3-peer)
                pred={}
                for name,(m,pl,value) in models.items():
                    if menu[name]:
                        prob=pl.predict_proba(m.decision_function(pd.DataFrame([x])[COLS]).reshape(-1,1))[0,1]
                        pred[name]=dict(p=float(prob),expected_r=float(value.predict([[prob]])[0]))
                extra=None
                if menu['continuation']:
                    from .momentum_advisory import estimate,live_frame
                    extra=estimate(live_frame(bound).get(s),x['spread_r'],side)
                from .momentum_advisory import phase_forecast
                transition=phase_forecast(s,bound)
                seal=now()
                if seal>=bound+180000 or seal-q.time_msc>10000:continue
                plan=dict(primary_grid=bound%1800000==0,bid=q.bid,ask=q.ask,risk=risk,geometry=g,point=sp.point,fee_price=g['fee']/sp.trade_contract_size,
                    features={k:float(v) if np.isfinite(v) else None for k,v in x.items()},pred=pred)
                if transition:plan['phase_transition']=transition
                if extra:plan['momentum']=extra
                c.execute('insert or ignore into alpha_seals values(?,?,?,?,?,?,?,?)',
                    (ver,bound,s,side,q.time_msc,received,seal,json.dumps(plan,allow_nan=False)))
    mature(c,ver,now())
    from .momentum_advisory import seal_menu,fill_menu,settle_menus,timing_cycle
    seal_menu(c,bound,now())
    for version, in c.execute("select version from momentum_menus where bound=? and fills is null order by json_type(decision,'$.versions') is not null",(bound,)).fetchall():
        fill_menu(c,bound,version)
    settle_menus(c,now())
    timing_cycle(c,bound,now())
    from .early_impulse import early_cycle
    early_cycle(c,bound,now())



