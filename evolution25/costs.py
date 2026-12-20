"""Causal cost estimates. Matched, closed MT5 round trips calibrate their own symbol only."""
from collections import defaultdict
from contextlib import closing
from datetime import UTC,datetime,timedelta
import json
from pathlib import Path

import numpy as np
import pandas as pd
from evolution20.rules import session
from evolution22.status import readonly
from evolution.demo_live import authority

ROOT=Path(__file__).resolve().parents[1]
ART=ROOT/"evolution25/results/deal_costs.json"


def summarize(mt,asof):
    rows=mt.history_deals_get(asof-timedelta(days=365),asof)
    if rows is None:raise ValueError("broker_history_unavailable")
    grouped=defaultdict(list)
    for d in rows:
        if d.position_id and d.type in (mt.DEAL_TYPE_BUY,mt.DEAL_TYPE_SELL):
            grouped[(d.symbol,d.position_id)].append(d)
    result=[]
    for (sym,_),g in grouped.items():
        g.sort(key=lambda d:(d.time_msc,d.ticket))
        # A completely matched entry and exit is required. Ignore reversals and partial history.
        enters=[d for d in g if d.entry==mt.DEAL_ENTRY_IN]
        exits=[d for d in g if d.entry==mt.DEAL_ENTRY_OUT]
        volume=sum(d.volume for d in enters)
        if not enters or not exits or len(enters)+len(exits)!=len(g) or volume<=0 or abs(volume-sum(d.volume for d in exits))>1e-7:
            continue
        if any(d.type!=enters[0].type for d in enters) or any(d.type==enters[0].type for d in exits):
            continue
        result.append(dict(symbol=sym,side=1 if enters[0].type==mt.DEAL_TYPE_BUY else -1,
            session=str(session(pd.to_datetime([enters[0].time_msc],unit="ms",utc=True))[0]),
            exit_ms=exits[-1].time_msc,commission=max(0.,-sum(d.commission+d.fee for d in g)/volume),
            financing=max(0.,-sum(d.swap for d in g)/volume),duration_hours=(exits[-1].time_msc-enters[0].time_msc)/3600000))
    return result


def commission_forecast(rows,symbol,side,session_name,decision_ms,fallback):
    eligible=[r for r in rows if r['exit_ms']<decision_ms and r['symbol']==symbol]
    for label,subset in [('symbol_side_session',[r for r in eligible if r['side']==side and r['session']==session_name]),
                         ('symbol_side',[r for r in eligible if r['side']==side]),('symbol',eligible)]:
        if len(subset)>=20:
            return float(np.quantile([r['commission'] for r in subset],.9)),dict(source=label,n=len(subset))
    return fallback,dict(source='archived_fee_assumption',n=len(eligible))


def calibrate():
    import MetaTrader5 as mt
    if not mt.initialize(timeout=5000):raise RuntimeError("MT5 unavailable")
    try:
        with closing(readonly(ROOT/'evolution/runtime/demo-live.sqlite3')) as ledger:
            authority(ledger,mt,execution=False)
            a=mt.account_info()
            if a.currency!="USD":raise ValueError("currency")
            at=datetime.now(UTC);rows=summarize(mt,at)
            authority(ledger,mt,execution=False)
        result=dict(observed_utc=at.isoformat(),server=a.server,currency=a.currency,source='history_deals_get',roundtrips=rows,
                    method='Matched complete round trips only. All deals are observations for transaction fees, not strategy performance.')
        ART.parent.mkdir(exist_ok=True,parents=True)
        tmp=ART.with_suffix('.tmp');tmp.write_text(json.dumps(result,allow_nan=False),encoding='utf8');tmp.replace(ART)
        print("matched broker round trips",len(rows))
    finally:mt.shutdown()

if __name__=='__main__':calibrate()
