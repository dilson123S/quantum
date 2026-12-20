"""Frozen continuation advisory; consumes the existing closed bars and direct quote."""
from functools import lru_cache
import hashlib
import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from .momentum_study import OUT,features,CRYPTOS,DAY,dt
from .feed import bars,mt

@lru_cache(maxsize=1)
def bundle():
    digest=(OUT/'frozen.sha256').read_text().strip()
    path=OUT/'candidate.joblib'
    if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('momentum fingerprint mismatch')
    return digest,joblib.load(path)

@lru_cache(maxsize=1)
def live_frame(bound):
    raw={s:bars(s,mt.TIMEFRAME_M5,dt(bound-2*DAY),dt(bound-1)) for s in CRYPTOS}
    if not all(len(r)>48 for r in raw.values()):return {}
    return {s:f.iloc[-1] for s,f in features(raw).items() if f.index[-1]==dt(bound)}

@lru_cache(maxsize=1)
def thesis_bundle():
    import json
    hashes=json.loads((OUT/'thesis_hashes.json').read_text())
    models={}
    for name,digest in hashes.items():
        path=OUT/f'{name}.joblib'
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('unexpected thesis model')
        models[name]=joblib.load(path)
    return hashes,models

def timing_reference(stage,spread_r):
    if stage==2:return 'immediate'
    if stage in (4,6) and spread_r>=.15:return 'better'
    if stage in (4,5,6):return 'recovery'
    if stage==1:return 'acceleration'
    return 'immediate'

def estimate(row,spread_r,side):
    if row is None or not row.valid or row.side!=side:return None
    ver,b=bundle();r=row.copy();r['spread_r']=spread_r
    X=pd.DataFrame([r])[b['cols']]
    out={}
    with threadpool_limits(limits=1):
        for k in ('net_r','boost_ev','exhaust','mfe','mae','tp','reach0.25','reach0.5','reach1.0','payback','seconds',*(f'q_{label}_{q}' for label in ('mfe','mae') for q in (.25,.5,.75))):
            m,cal=b['models'][30,k]
            if isinstance(m,float):v=m
            elif hasattr(cal,'predict_proba'):v=cal.predict_proba(m.decision_function(X).reshape(-1,1))[0,1]
            else:v=m.predict(X)[0]+cal
            out[k]=float(v)
    out['reach0.5']=min(out['reach0.25'],out['reach0.5']);out['reach1.0']=min(out['reach0.5'],out['reach1.0'])
    hashes,models=thesis_bundle()
    for name,(cols,m,cal) in models.items():
        out[name]=float(cal.predict_proba(m.decision_function(X[cols]).reshape(-1,1))[0,1])
    for label in ('mfe','mae'):
        keys=[f'q_{label}_{q}' for q in (.25,.5,.75)]
        vals=np.sort([out[key] for key in keys])
        out.update(zip(keys,(np.maximum(vals,0) if label=='mfe' else np.minimum(vals,0)).tolist()))
    return dict(version=ver,timing_reference=timing_reference(int(r.stage),spread_r),timing_version='phase-timing-v1',thesis_versions=hashes,stage=int(r.stage),location=int(r.location),inputs=[float(v) if np.isfinite(v) else None for v in X.iloc[0]],forecast=out)

def seal_menu(c,bound,at):
    """One prospective decision per closed bar, then obtain fresh fills after the seal."""
    import json
    from .feed import now
    from .pricing import bracket
    from .alpha_discovery import SPEC
    from .momentum_study import pair_scores
    c.execute("""create table if not exists momentum_menus(version text,bound integer,seal integer,decision text,
        fills text,primary key(version,bound))""")
    ver,b=bundle()
    if not bound+20000<=at<bound+150000 or c.execute('select 1 from momentum_menus where version=? and bound=?',(ver,bound)).fetchone():return
    frames=live_frame(bound);candidates=[]
    if len(frames)!=4:return
    rows={s:(seal,json.loads(p)) for s,seal,p in c.execute("select symbol,seal,plan from alpha_seals where bound=? and seal<=? and json_type(plan,'$.momentum')='object'",(bound,at))}
    for s,r in frames.items():
        if not r.valid:continue
        if s not in rows:
            if not c.execute('select 1 from alpha_scan where bound=? and symbol=? and side=?',(bound,s,int(r.side))).fetchone():return
            continue
        stamp,p=rows[s];m=p['momentum']
        if m['version']!=ver:return
        candidates.append((s,int(r.side),p,m))
    if not candidates:return
    table=pd.DataFrame([dict(zip(b['cols'],m['inputs']),bound=bound,symbol=s) for s,_,_,m in candidates])
    rank=pair_scores(table,b['cols'],b['rank']);ev=[m['forecast']['net_r'] for _,_,_,m in candidates]
    choices=dict(A=min(table.symbol),F=table.symbol.iloc[np.argmax(ev)],G=table.symbol.iloc[np.argmax(rank)])
    from .early_impulse import select,policy_versions
    ref=table.copy().set_index('symbol')
    for symbol,side,p,m in candidates:
        row=frames[symbol]
        # ATR from the closed displacement is not available when displacement is zero.
        ref.loc[symbol,'room_r']=float(row.room)*p['features']['atr_to_r'] if 'atr_to_r' in p['features'] else float('nan')
        if not np.isfinite(ref.loc[symbol,'room_r']):
            from .alpha_advisory import closed_features
            ref.loc[symbol,'room_r']=float(row.room)*closed_features(bound)[symbol].atr/p['risk']
        ref.loc[symbol,'med_mfe']=m['forecast'].get('q_mfe_0.5',float('nan'))
    refs=select(ref)
    seal=now()
    if seal>=bound+150000:return
    c.execute("insert or ignore into momentum_menus values(?,?,?,?,null)",(ver,bound,seal,json.dumps(dict(choices=choices,menu=table.symbol.tolist(),rank=rank.tolist(),ev=ev))))
    signature=hashlib.sha256((ver+str(sorted(policy_versions().items()))).encode()).hexdigest()
    c.execute("insert or ignore into momentum_menus values(?,?,?,?,null)",(signature,bound,seal,json.dumps(dict(choices={k:v for k,v in refs.items() if v},references=refs,menu=table.symbol.tolist(),context={s:dict(stage=int(r.stage),spread_r=float(r.spread_r),room_r=float(r.room_r) if np.isfinite(r.room_r) else None) for s,r in ref.iterrows()},versions=policy_versions()))))
    # Fill only when broker timestamps prove this quote arrived after the decision.

def fill_menu(c,bound,version=None):
    import json
    from .feed import now
    from .alpha_discovery import SPEC
    ver=version or bundle()[0]
    row=c.execute('select seal,decision from momentum_menus where version=? and bound=? and fills is null',(ver,bound)).fetchone()
    if not row:return
    seal,d=row;out={}
    d=json.loads(d);common={}
    if 'versions' in d:
        original=c.execute("select decision,fills from momentum_menus where bound=? and seal=? and version=?",(bound,seal,bundle()[0])).fetchone()
        if original:
            shared=set(json.loads(original[0])['choices'].values()) & set(d['choices'].values())
            if shared and original[1] is None:return
            common={s:v for s,v in json.loads(original[1] or '{}').items() if s in shared}
    for s in sorted(set(d['choices'].values())):
        if s in common:
            out[s]=common[s];continue
        q=mt.symbol_info_tick(s);received=now()
        if not q or not seal<q.time_msc<=received<bound+180000 or received-q.time_msc>10000 or not 0<q.bid<q.ask:
            if received<bound+165000:return
            out[s]={'status':'missing_quote'};continue
        p=json.loads(c.execute("select plan from alpha_seals where symbol=? and bound=? and json_type(plan,'$.momentum')='object'",(s,bound)).fetchone()[0])
        g=p['geometry'];sp=SPEC[s];side=g['side'];mark=q.bid if side==1 else q.ask
        entry=(q.ask if side==1 else q.bid)+side*sp['point']
        ok=min(side*(mark-g['stop']),side*(g['target']-mark))>=max(sp['trade_tick_size'],sp['point']*sp['trade_stops_level'])
        out[s]=dict(status='virtual' if ok else 'geometry',entry=entry,bid=q.bid,ask=q.ask,broker=q.time_msc,receipt=received,
                    side=side,sl=g['stop'],tp=g['target'],cost_price=entry*.00015+sp['point'])
    c.execute('update momentum_menus set fills=? where version=? and bound=? and fills is null',(json.dumps(out),ver,bound))

def settle_menus(c, at):
    """Value the first sampled exit only while direct quote coverage is continuous."""
    import json
    from .alpha_discovery import SPEC
    from .feed import FEE_RATE
    from .pricing import settlement
    c.execute("""create table if not exists momentum_results(version text,bound integer,symbol text,
        state text,details text,primary key(version,bound,symbol))""")
    c.execute("""update momentum_menus set fills='{}' where fills is null and bound+180000<=?""",(at,))
    jobs=c.execute("""select m.version,m.bound,j.key,j.value from momentum_menus m,json_each(m.fills) j
        where m.bound+2010000<=? and json_extract(j.value,'$.status')='virtual'
        and not exists(select 1 from momentum_results r where r.version=m.version
        and r.bound=m.bound and r.symbol=j.key) order by m.bound limit 12""",(at,)).fetchall()
    for version,bound,s,body in jobs:
        f=json.loads(body); start=f['broker'];end=start+1800000;spec=SPEC[s]
        ticks=c.execute("""select broker,bid,ask from alpha_direct where symbol=? and broker>?
            and broker<=? and receipt>=broker and receipt-broker<=10000 order by broker,receipt""",
            (s,start,end+15000)).fetchall()
        state='gap';details={}
        if ticks:
            t,b,a=np.asarray(ticks).T
            first_gap=np.flatnonzero(np.diff(np.r_[start,t])>15000)
            n=first_gap[0] if len(first_gap) else len(t)
            plan=dict(side=f['side'],entry=f['entry'],stop=f['sl'],target=f['tp'],
                mid=(f['ask']+f['bid'])/2,fee=f['entry']*spec['trade_contract_size']*FEE_RATE)
            result=settlement(plan,t[:n],b[:n],a[:n],end,spec,1)
            if result:
                state='sampled_direct';details=result
        c.execute('insert or ignore into momentum_results values(?,?,?,?,?)',
                  (version,bound,s,state,json.dumps(details)))

def timing_cycle(c,bound,at):
    """Record observed triggers and price each virtual leg on a subsequent fresh quote."""
    import json
    from .alpha_discovery import SPEC
    from .feed import now, FEE_RATE
    names=('immediate','15','30','60','120','acceleration','pullback','recovery','better','extension')
    c.execute("""create table if not exists momentum_timing(version text,bound integer,symbol text,
        policy text,seal integer,fill text,outcome text,primary key(version,bound,symbol,policy))""")
    ver,_=bundle()
    for s,stamp,body in c.execute("""select symbol,seal,plan from alpha_seals where bound=?
            and json_type(plan,'$.momentum')='object'""",(bound,)).fetchall() if at<bound+180000 else ():
        p=json.loads(body);g=p['geometry'];side=g['side'];risk=p['risk'];sp=SPEC[s]
        if p['momentum']['version']!=ver:continue
        q=mt.symbol_info_tick(s);seen=now()
        if not q or not stamp<=q.time_msc<=seen<bound+180000 or seen-q.time_msc>10000 or not 0<q.bid<=q.ask:continue
        tape=c.execute("""select broker,bid,ask from alpha_direct where symbol=? and broker>=? and broker<=?
            and receipt<=? order by broker,receipt""",(s,stamp,q.time_msc,seen)).fetchall()
        t,b,a=np.array([(stamp,p['bid'],p['ask']),*tape,(q.time_msc,q.bid,q.ask)]).T
        mark=b if side==1 else a
        if np.diff(t).max()>15000 or min((side*(mark-g['stop'])).min(),(side*(g['target']-mark)).min())<=0:continue
        entry=(q.ask if side==1 else q.bid)+side*sp['point']
        if min(side*(mark[-1]-g['stop']),side*(g['target']-mark[-1]))<max(sp['point']*sp['trade_stops_level'],sp['trade_tick_size']):continue
        m=side*(a+b-(p['bid']+p['ask']))/(2*risk)
        j,k=np.searchsorted(t,[t[-1]-10000,t[-1]-20000],side='right')-1
        v=m[-1]-m[j];old=m[j]-m[k]
        triggers=dict(immediate=True,acceleration=k>=0 and v>old>0,pullback=m[-1]<=-.15,
            recovery=k>=0 and old<0<v and m.min()<=-.10,better=side*(entry-g['entry'])<=-.1*risk,
            extension=m[-1]>.25 and m[-1]>=m.max())
        timing=p['momentum'].get('timing_reference')
        if timing:triggers['phase_v1']=triggers[timing]
        for name in (*names,'phase_v1') if timing else names:
            row=c.execute('select seal,fill from momentum_timing where version=? and bound=? and symbol=? and policy=?',(ver,bound,s,name)).fetchone()
            if row:
                if row[1] is None and row[0]<q.time_msc and (name!='phase_v1' or timing!='better' or triggers['better']):
                    f=dict(status='virtual',entry=entry,bid=q.bid,ask=q.ask,broker=q.time_msc,receipt=seen,side=side,sl=g['stop'],tp=g['target'],deadline=stamp+1800000)
                    c.execute('update momentum_timing set fill=? where version=? and bound=? and symbol=? and policy=? and fill is null',(json.dumps(f),ver,bound,s,name))
            elif (0<=seen-bound-int(name)*1000<=10000 if name.isdigit() else triggers[name]):
                c.execute('insert or ignore into momentum_timing values(?,?,?,?,?,null,null)',(ver,bound,s,name,now()))
    from .pricing import settlement
    jobs=c.execute("""select version,bound,symbol,policy,fill from momentum_timing
         where outcome is null and bound+2010000<=? order by bound limit 40""",(at,)).fetchall()
    for version,start,s,name,body in jobs:
        result={'state':'unfilled'}
        if body:
            f=json.loads(body);sp=SPEC[s];end=f['deadline']
            tape=c.execute('select broker,bid,ask from alpha_direct where symbol=? and broker>? and broker<=? order by broker,receipt',(s,f['broker'],end+15000)).fetchall()
            result={'state':'gap'}
            if tape:
                t,b,a=np.asarray(tape).T;gaps=np.flatnonzero(np.diff(np.r_[f['broker'],t])>15000)
                n=gaps[0] if len(gaps) else len(t)
                g=dict(side=f['side'],entry=f['entry'],stop=f['sl'],target=f['tp'],mid=(f['bid']+f['ask'])/2,
                       fee=f['entry']*FEE_RATE*sp['trade_contract_size'])
                leg=settlement(g,t[:n],b[:n],a[:n],end,sp,1)
                if leg:result=dict(state='sampled_direct',**leg)
        c.execute('update momentum_timing set outcome=? where version=? and bound=? and symbol=? and policy=?',
                  (json.dumps(result),version,start,s,name))


@lru_cache(maxsize=1)
def phase_bundle():
    import json
    from .early_impulse import OUT as folder
    raw=(folder/'phase_probabilities.json').read_bytes()
    fingerprint=hashlib.sha256(raw).hexdigest()
    if fingerprint!=(folder/'phase_probabilities.sha256').read_text().strip():
        raise ValueError('unexpected transition model fingerprint')
    return fingerprint,json.loads(raw)

def phase_forecast(symbol,bound):
    from .early_impulse import market_frame
    r=market_frame(bound).get(symbol)
    if r is None:return None
    version,models=phase_bundle();out={}
    for k,m in models.items():
        h,src,dst=k.split(':')
        if r.phase!=src:continue
        key=symbol+('_high' if r.efficiency>=m['eff_cut'] else '_low')
        out[f'{h}:{dst}']=dict(p=m['probabilities'].get(key,m['prior']),prior=m['prior'])
    return dict(version=version,previous=r.previous,phase=r.phase,side=int(r.side),probabilities=out)
