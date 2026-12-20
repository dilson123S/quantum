"""Read-only reconciliation of the first XRP virtual fill with pre-seal inputs and MT5 quote history."""
import json,sqlite3
import numpy as np
from .early_impulse import OUT
from .momentum_advisory import bundle
from .momentum_study import ROOT,DAY,dt
from .alpha_discovery import SPEC
from .feed import connected,mt,bars,now
from .pricing import settlement
from evolution22.status import readonly
from .entry_direction import structure
from .router import resample

def run():
    with readonly(ROOT/'evolution26/results/shadow.sqlite3') as c:
        ver,bound,seal,choice,body=c.execute('select * from momentum_menus order by seal limit 1').fetchone()
        fill=json.loads(body)['XRPUSD'];p=json.loads(c.execute("select plan from alpha_seals where bound=? and symbol='XRPUSD' and side=-1",(bound,)).fetchone()[0])
        recorded=c.execute("select state,details from momentum_results where version=? and bound=? and symbol='XRPUSD'",(ver,bound)).fetchone()
    m=p['momentum'];features=dict(zip(bundle()[1]['cols'],m['inputs']));sym='XRPUSD';sp=SPEC[sym]
    start=fill['broker'];deadline=start+1800000;seen=now()
    with connected():
        tape=mt.copy_ticks_range(sym,dt(start-1000),dt(min(seen,deadline+15000)),mt.COPY_TICKS_ALL)
        peers={}
        for s in ('BTCUSD','ETHUSD','XRPUSD'):
            f=structure(resample(bars(s,mt.TIMEFRAME_M5,dt(bound-2*DAY),dt(bound-1)),5))
            peers[s]=dict(close=str(f.index[-1]),signed_3bar_atr=float(f.v3.iloc[-1]*3),signed_12bar_atr=float(f.v12.iloc[-1]*12))
    obs=tape[(tape['time_msc']>start)&(tape['bid']>0)&(tape['ask']>=tape['bid'])]
    t=obs['time_msc'];b=obs['bid'];a=obs['ask'];side=fill['side'];fee=fill['entry']*.00015*sp['trade_contract_size']
    plan=dict(side=side,stop=round(fill['sl'],int(round(-np.log10(sp['point'])))),target=round(fill['tp'],int(round(-np.log10(sp['point'])))),entry=fill['entry'],mid=(fill['ask']+fill['bid'])/2,fee=fee)
    leg=settlement(plan,t,b,a,deadline,sp,1)
    n=np.searchsorted(t,leg['end'],side='right') if leg else len(t)
    times=np.r_[start,t[:n]];marks=np.r_[fill['ask'],a[:n]]
    usd=((fill['entry']-marks)-sp['point'])*sp['trade_contract_size']-fee
    crosses=np.flatnonzero(usd>0)
    d=dict(as_of=dt(seen).isoformat(),seal=dt(seal).isoformat(),fill=fill,recorded=dict(recorded) if recorded else None,
        choice=json.loads(choice),stage=m['stage'],location=m['location'],features=features,original_forecast=m['forecast'],peer_reconstruction=peers,
        spread=fill['ask']-fill['bid'],sl_dist=abs(fill['sl']-fill['entry']),tp_dist=abs(fill['tp']-fill['entry']),
        contract=sp['trade_contract_size'],point=sp['point'],n=int(n),max_gap_s=float(np.diff(times).max()/1000) if n else None,
        first_positive_seconds=(int(times[crosses[0]])-start)/1000 if len(crosses) else None,
        first_positive_utc=dt(int(times[crosses[0]])).isoformat() if len(crosses) else None,
        executable_max_per_lot=float(max(0,max(usd))),executable_min_per_lot=float(min(0,min(usd))),outcome=leg,
        complete=bool(leg),exit_utc=dt(leg['end']).isoformat() if leg else None)
    (OUT/'xrp_audit.json').write_text(json.dumps(d,indent=2),encoding='utf-8')
    print(d['as_of'],d['outcome'],d['max_gap_s'],d['first_positive_seconds'])
    return d
if __name__=='__main__':run()

