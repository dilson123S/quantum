"""Advisory scenario decisions, persisted in the existing observer transaction."""
import json,hashlib
from pathlib import Path
from functools import lru_cache
import numpy as np
import pandas as pd
from .scenario_study import OUT,XCOL,HS,ARMS,SPEC,M,pack,family,classify
from .scenario_model import predict,frozen
from .scenario_books import choose
from .feed import now,mt,CRYPTOS
from .pricing import bracket,settlement

@lru_cache(maxsize=1)
def version():
    digest=hashlib.sha256(frozen()[0].encode())
    for name in ('scenario_study','scenario_model','scenario_books','scenario_advisory'):
        digest.update(Path(__file__).with_name(name+'.py').read_bytes())
    return digest.hexdigest()

def schema(c):
    c.execute("""create table if not exists scenario_menus(version text,bound integer,seal integer,plan text,
        arms text,result text,primary key(version,bound))""")
    c.execute("""create table if not exists scenario_coverage(bound integer primary key,checked integer,status text,symbols text)""")
    c.execute("""create table if not exists scenario_outlooks(version text,bound integer,h integer,available integer,
        evidence text,primary key(version,bound,h))""")

def seal(c,bound,at):
    from .alpha_advisory import closed_features
    from .momentum_advisory import live_frame
    from .early_impulse import market_frame
    ver=version()
    if not bound+15000<=at<bound+145000 or c.execute('select 1 from scenario_menus where version=? and bound=?',(ver,bound)).fetchone():return
    seq=closed_features(bound);mf=live_frame(bound);birth=market_frame(bound)
    if any(s not in mf or s not in birth or s not in seq for s in CRYPTOS):return
    pre={};data=[];eligible=[];unpriced={}
    peer=np.mean([r.v3 for r in seq.values()])
    for s in CRYPTOS:
        q=mt.symbol_info_tick(s);recv=now()
        if not q or not bound<=q.time_msc<=recv or recv-q.time_msc>10000 or not 0<q.bid<=q.ask:return
        r=seq[s];sp=SPEC[s]
        for side in (-1,1):
            key=f'{s}/{side}';dist=max(1.25*r.atr,r.price-r.lo if side==1 else r.hi-r.price)
            g=bracket(dict(side=side,dist=dist),q.bid,q.ask,sp,1)
            if not g:
                unpriced[key]=dict(phase=birth[s].phase,side=side,bid=q.bid,ask=q.ask,broker=q.time_msc,reason='contract_geometry')
                continue
            risk=abs(g['entry']-g['stop']);x,menu=pack(r,side,risk,q.ask-q.bid,peer,mf[s],birth[s]);fam=family(x,menu)
            # The existing birth observer owns the episode identity (no repeat within 30m).
            if x['early'] and c.execute("select 1 from early_episodes where symbol=? and bound between ? and ? and json_extract(plan,'$.side')=?",(s,bound-1799999,bound-1,side)).fetchone():
                x['early']=0;fam=family(x,menu)
            fprior=c.execute("select json_extract(plan,'$.momentum.forecast.net_r') from alpha_seals where bound=? and symbol=? and side=?",(bound,s,side)).fetchone()
            ref=float(fprior[0]) if fprior and fprior[0] is not None else None
            if menu['continuation'] and ref is None:return
            ctx={k:float(v) if np.isfinite(v) else None for k,v in x.items()}
            pre[key]=dict(symbol=s,side=side,family=fam,F=ref,geometry=g,risk=risk,bid=q.bid,ask=q.ask,broker=q.time_msc,
                         context=ctx,menu={k:bool(v) for k,v in menu.items()},room_r=float(x['room']*r.atr/risk) if np.isfinite(x['room']) else None)
            data.append(dict(ctx,family=fam));eligible.append(key)
    if not data:return
    forecasts=predict(data);rows=[]
    for key,z in zip(eligible,forecasts):
        p=pre[key];p['prediction']=z
        for arm,scores in z['actions'].items():
            rows.append(dict(symbol=p['symbol'],side=p['side'],family=p['family'],arm=arm,**p['context'],continuation=p['menu']['continuation'],
                F=p['F'],H=z['horizons'][30]['expected_r'],**scores,id=key+'/'+arm))
    picks=choose(pd.DataFrame(rows).set_index('id')) if rows else {}
    stamp=now()
    if stamp>=bound+150000 or any(stamp-p['broker']>10000 for p in pre.values()):return
    actions={k:({'trigger':stamp} if k.endswith('/immediate') else {}) for k in set(picks.values()) if k}
    c.execute('insert or ignore into scenario_menus values(?,?,?,?,?,null)',(ver,bound,stamp,json.dumps(dict(model=frozen()[0],forecasts=pre,
      contract_rejections=unpriced,picks=picks),allow_nan=False),json.dumps(actions)))

def quotes(c,s,start,end):
    return c.execute('select broker,bid,ask from alpha_direct where symbol=? and broker>? and broker<=? and receipt>=broker and receipt-broker<=10000 order by broker,receipt',(s,start,end)).fetchall()

def advance(c,at):
    for ver,b,stamp,raw,araw in c.execute('select version,bound,seal,plan,arms from scenario_menus where result is null').fetchall():
        p=json.loads(raw);arms=json.loads(araw);end=stamp+30*M
        if at<=stamp+120000:
            for key,arm in arms.items():
                if arm.get('fill'):continue
                s,side,rule=key.split('/');f=p['forecasts'][s+'/'+side];side=int(side);sp=SPEC[s];g=f['geometry'];q=mt.symbol_info_tick(s);seen=now()
                if not q or not stamp<q.time_msc<=seen<=stamp+120000 or seen-q.time_msc>10000 or not 0<q.bid<=q.ask:continue
                tape=quotes(c,s,stamp,q.time_msc)
                t,bid,ask=np.asarray([(stamp,f['bid'],f['ask']),*tape,(q.time_msc,q.bid,q.ask)]).T
                mark=bid if side==1 else ask
                if np.diff(t).max()>15000 or min((side*(mark-g['stop'])).min(),(side*(g['target']-mark)).min())<=0:continue
                entry=(q.ask if side==1 else q.bid)+side*sp['point']
                if min(side*(mark[-1]-g['stop']),side*(g['target']-mark[-1]))<max(sp['point']*sp['trade_stops_level'],sp['trade_tick_size']):continue
                move=side*((q.ask+q.bid)/2-g['mid'])/f['risk'];improved=side*(g['entry']-entry)/f['risk']>=.10
                if 'trigger' not in arm:
                    if rule=='confirm' and move>=.12 or rule=='better' and improved:arm['trigger']=seen
                elif q.time_msc>arm['trigger'] and (rule!='better' or improved):
                    arm['fill']=dict(broker=q.time_msc,receipt=seen,entry=entry,mid=(q.ask+q.bid)/2,bid=q.bid,ask=q.ask)
        if at>end+15000:
            for key,arm in arms.items():
                s,side,rule=key.split('/');f=p['forecasts'][s+'/'+side];side=int(side);sp=SPEC[s];g=f['geometry'];fill=arm.get('fill')
                start=fill['broker'] if fill else stamp;limit=end if fill else stamp+120000
                ticks=quotes(c,s,start,limit+15000);arm['state']='gap'
                if not ticks:continue
                t,bid,ask=np.asarray(ticks).T;gaps=np.flatnonzero(np.diff(np.r_[start,t])>15000);n=gaps[0] if len(gaps) else len(t)
                if not fill:
                    if n and t[n-1]>=limit:arm['state']='unfilled'
                    continue
                px=fill['entry'];geo=dict(g,entry=px,mid=fill['mid'],fee=px*sp['trade_contract_size']*.00015)
                leg=settlement(geo,t[:n],bid[:n],ask[:n],end,sp,1)
                if leg:arm.update(state='sampled_direct',outcome=leg,net_r=leg['net']/((abs(px-g['stop'])+2*sp['point']+px*.00015)*sp['trade_contract_size']))
            result={k:arms[v] if v else dict(state='wait',net_r=0.) for k,v in p['picks'].items()}
            c.execute('update scenario_menus set arms=?,result=? where version=? and bound=? and result is null',(json.dumps(arms),json.dumps(result),ver,b))
        elif json.dumps(arms)!=araw:c.execute('update scenario_menus set arms=? where version=? and bound=?',(json.dumps(arms),ver,b))

def outlooks(c,at):
    for h in HS:
        for ver,b,stamp,raw in c.execute("""select version,bound,seal,plan from scenario_menus m where seal+?<?
         and not exists(select 1 from scenario_outlooks o where o.version=m.version and o.bound=m.bound and o.h=?) order by bound limit 4""",(h*M+15000,at,h)).fetchall():
            end=stamp+h*M;out={}
            for k,f in json.loads(raw)['forecasts'].items():
                s=f['symbol'];ticks=quotes(c,s,stamp,end+15000);out[k]=dict(state='gap')
                if not ticks:continue
                t,bid,ask=np.asarray(ticks).T;j=np.searchsorted(t,end)
                if j==len(t) or np.diff(np.r_[stamp,t[:j+1]]).max()>15000:continue
                move=f['side']*(np.r_[f['geometry']['mid'],(bid[:j+1]+ask[:j+1])/2]-f['geometry']['mid'])/f['risk']
                label=classify(move,f['menu']['breakout'],f['context']['stage'])
                out[k]=dict(state='market_label',label=label,direction=int(move[-1]>0))
            c.execute('insert or ignore into scenario_outlooks values(?,?,?,?,?)',(ver,b,h,at,json.dumps(out)))

def cycle(c,bound):
    if not (OUT/'scenario.sha256').exists():return
    schema(c)
    at=now()
    coverage=c.execute('select checked,status from scenario_coverage where bound=?',(bound,)).fetchone()
    if not coverage or coverage[1]=='awaiting_quotes' and at-coverage[0]>=5000:
        detail={}
        for s in CRYPTOS:
            q=mt.symbol_info_tick(s)
            detail[s]=dict(tick=int(q.time_msc) if q else None,age_ms=at-q.time_msc if q else None)
        status='window_expired' if at>=bound+150000 else 'awaiting_quotes'
        c.execute("""insert into scenario_coverage values(?,?,?,?) on conflict(bound) do update set
            checked=excluded.checked,status=excluded.status,symbols=excluded.symbols""",(bound,at,status,json.dumps(detail)))
    seal(c,bound,at)
    c.execute("""update scenario_coverage set status='sealed' where bound=? and status!='sealed'
        and exists(select 1 from scenario_menus where bound=?)""",(bound,bound))
    advance(c,now());outlooks(c,now())
