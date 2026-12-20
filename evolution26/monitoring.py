"""Monitoring and statistics for the independently scheduled observer."""
from functools import lru_cache
import json
from .feed import *
from .advisers import advice
from .exits import alternatives

@lru_cache(2)
def model_at(stamp):
    return json.loads((OUT/'advisers.json').read_text())
def historical_vote(arm,f,at):
    p=OUT/'advisers.json'
    m=model_at(p.stat().st_mtime_ns) if p.exists() else {}
    v=advice(m.get('models',{}).get(arm),f,at);v['version']=m.get('version','technical-v1')
    v['authority']='consultative';v['funded_action']='technical_shadow'
    return v
def detailed_label(r,p,s,at,v):
    from .pricing import prices
    a=mt.copy_ticks_range(r['symbol'],dt(r['entry_ms']),dt(v['end']+1),mt.COPY_TICKS_ALL)
    if a is None: return dict(v,alternative_coverage='missing_history')
    a=a[(a['time_msc']>r['entry_ms'])&(a['time_msc']<=v['end'])&(a['ask']>=a['bid'])&(a['bid']>0)]
    if not len(a) or a['time_msc'][-1]!=v['end']:return dict(v,alternative_coverage='incomplete')
    paths=alternatives(p,a['time_msc'],a['bid'],a['ask'],r['entry_ms'],v,s,1)
    # An unallocated unit is hypothetical. A partial needs a booked, divisible contract volume.
    paths['HALF']['conditional_on_divisibility']=True
    marks=prices(a['bid'],a['ask'],1,p['side'],False)
    pnl=(marks-p['entry'])*p['side']*s['trade_contract_size']-p['fee']
    vote=json.loads(r['vote']);candidate=paths.get(vote.get('exit','HOLD'),paths['HOLD'])
    delta=(0 if vote['action']=='ABSTAIN' else candidate['net'])-v['net']
    return dict(v,alternatives=paths,increment_r=delta/p['unit'],protected_r=max(0,delta)/p['unit'] if v['net']>0 else 0,
        forgone_r=min(max(v['net'],0),max(-delta,0))/p['unit'],avoided_r=min(max(-v['net'],0),max(delta,0))/p['unit'],
        introduced_loss_r=max(0,-(v['net']+delta)-max(0,-v['net']))/p['unit'],
        full_mfe_r=max(0,float(max(pnl)),v['net'])/p['unit'],full_mae_r=min(0,float(min(pnl)),v['net'])/p['unit'],
        facts=dict(exit=v['reason'],cost_usd_per_lot=v['cost'],market=r['market'],elapsed_ms=v['end']-r['entry_ms']),
        diagnosis="trayectoria ejecutable hipotética",causal_attribution=None)
def quote_snapshot(specs,at):
    cp=OUT/'calendar.json';templates=json.loads(cp.read_text())['symbols'] if cp.exists() else {}
    out={}
    for n in list(specs)+list(TRAD):
        q=mt.symbol_info_tick(n);sp=mt.symbol_info(n)
        at=now()
        ok=bool(q and q.ask>=q.bid>0 and 0<=at-q.time_msc<180000)
        out[n]=dict(symbol=n,market="crypto" if n in CRYPTOS else "synthetic" if n in SYNTH else "traditional",
            estado="cotización fresca" if ok else "cotización futura" if q and q.time_msc>at else "sin cotización fresca",age_ms=at-q.time_msc if q else None,
            spread=q.ask-q.bid if q else None,hours=templates.get(n,{}).get("public_gmt"),minimum=sp.volume_min if sp else None)
    publish('market.json',out)


def correlations(bound):
    frame={}
    for sym in CRYPTOS+SYNTH+TRAD:
        g=bars(sym,mt.TIMEFRAME_H1,dt(bound-8*DAY),dt(bound-3600000))
        if len(g):frame[sym]=g.close
    cov=pd.DataFrame(frame).pct_change(fill_method=None).tail(168).corr(min_periods=48)
    return cov

