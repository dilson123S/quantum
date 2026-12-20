"""Deriv-Demo read-only contract and valuation audit. No trading requests."""
from contextlib import closing
from datetime import UTC, datetime, timedelta
import json
import math
from pathlib import Path
import time

import MetaTrader5 as mt
import numpy as np
import pandas as pd

from evolution.demo_live import authority
from evolution22.status import readonly
from evolution24.validation import universe
from strategy_lab.market import archive, engine


ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "results"
FIELDS = ("volume_min","volume_step","volume_max","volume_limit","trade_contract_size","trade_tick_size",
          "trade_tick_value_profit","trade_tick_value_loss","currency_profit","currency_margin",
          "point","digits","trade_calc_mode","trade_stops_level","trade_freeze_level","trade_mode",
          "margin_initial","margin_maintenance","margin_hedged","swap_long","swap_short",
          "swap_mode","swap_rollover3days","visible")


def value(fun,*args):
    result=fun(*args)
    if result is None or not math.isfinite(result):
        raise ValueError((fun.__name__,args,mt.last_error()))
    return result


def spec_record(symbol,group):
    info=mt.symbol_info(symbol)
    tick=mt.symbol_info_tick(symbol)
    stamp=time.time_ns()//1_000_000
    if not info or not tick or not (0 < tick.bid <= tick.ask):
        raise RuntimeError("Contrato o precios ausentes para "+symbol)
    fields={k:getattr(info,k) for k in FIELDS}
    fields["quote"]=dict(bid=tick.bid,ask=tick.ask,source_ms=tick.time_msc,received_ms=stamp,
                         age_ms=stamp-tick.time_msc)
    reference=archive.SPECS[symbol]
    fields["archived_differences"]={k:dict(archive=reference[k],current=fields[k]) for k in FIELDS
                                    if k in reference and fields[k]!=reference[k]}
    nominal=group[group.cost==1].copy()
    distance=(nominal.entry_price-nominal.stop).abs()
    row=nominal.loc[(distance-distance.median()).abs().idxmin()]
    gap=abs(row.entry_price-row.stop)
    fields["reference"]=dict(signal_ms=int(row.signal_ms),arm=row.arm,historical_entry=row.entry_price,
                             historical_stop=row.stop,reference_distance=gap)
    probes=[]
    for label,action,side,start in (("buy",mt.ORDER_TYPE_BUY,1,tick.ask),("sell",mt.ORDER_TYPE_SELL,-1,tick.bid)):
        stop=round(round((start-side*gap)/info.trade_tick_size)*info.trade_tick_size,info.digits)
        for volume in sorted({info.volume_min,max(.02,info.volume_min)}):
            loss=-value(mt.order_calc_profit,action,symbol,volume,start,stop)
            margin=value(mt.order_calc_margin,action,symbol,volume,start)
            if loss<=0 or margin<=0:raise ValueError((symbol,loss,margin))
            probes.append(dict(side=label,volume=volume,entry=start,stop=stop,loss_usd=loss,margin_usd=margin))
    fields["probes"]=probes
    return fields


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    rows=universe().query("cost in [1,1.5,2]").copy()
    if not mt.initialize(timeout=5000):raise RuntimeError(mt.last_error())
    try:
        with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as db:
            authority(db,mt,execution=False)
            a=mt.account_info()
            if a.currency!="USD":raise ValueError("Se requiere cuenta USD")
            report=dict(observed_utc=datetime.now(UTC).isoformat(),server=a.server,currency=a.currency,
                        equity=a.equity,balance=a.balance,margin_free=a.margin_free,margin_used=a.margin,
                        leverage=a.leverage,mt5_package=mt.__version__,symbols={})
            valuations=[]
            for symbol,group in rows.groupby("symbol"):
                spec=spec_record(symbol,group)
                report["symbols"][symbol]=spec
                for r in group.itertuples():
                    action=mt.ORDER_TYPE_BUY if r.side==1 else mt.ORDER_TYPE_SELL
                    margin=value(mt.order_calc_margin,action,symbol,1.,r.entry_price)
                    loss=-value(mt.order_calc_profit,action,symbol,1.,r.entry_price,r.stop)
                    loss_min=-value(mt.order_calc_profit,action,symbol,spec["volume_min"],r.entry_price,r.stop)
                    if min(loss,margin,loss_min)<=0:raise ValueError((symbol,r.signal_ms))
                    analytic=abs(r.entry_price-r.stop)*engine.scale(archive.SPECS[symbol],r.stop)
                    valuations.append(dict(arm=r.arm,symbol=symbol,signal_ms=int(r.signal_ms),cost=r.cost,
                        margin_per_lot=margin,stop_usd_per_lot_mt5=loss,raw_stop_usd_archive=analytic,
                        stop_usd_at_broker_min=loss_min,reserve_usd_archive=r.unit_risk,net_usd_archive=r.net,
                        closure_identity_error=r.net-(r.gross-r.spread-r.slip-r.fee+r.swap)))
            # Deal costs across this account, excluding funding transactions and deposits.
            end=datetime.now(UTC)
            deals=mt.history_deals_get(end-timedelta(days=365),end)
            report["deal_cost_evidence"] = None if deals is None else {}
            if deals is not None:
                for sym in report["symbols"]:
                    q=[d for d in deals if d.symbol==sym and d.type in (mt.DEAL_TYPE_BUY,mt.DEAL_TYPE_SELL)]
                    report["deal_cost_evidence"][sym]=dict(deals=len(q),nonzero_commissions=sum(d.commission!=0 for d in q),
                        commission_usd=sum(d.commission for d in q),fee_usd=sum(d.fee for d in q),swap_usd=sum(d.swap for d in q))
            authority(db,mt,execution=False)
            if mt.account_info().login!=a.login:raise RuntimeError("Identidad de cuenta cambió durante la lectura")
    finally:mt.shutdown()
    data=pd.DataFrame(valuations)
    if len(data)!=2232 or data.duplicated(["arm","symbol","signal_ms","cost"]).any():raise ValueError("Cobertura incompleta")
    if data.closure_identity_error.abs().max()>1.e-6:raise ValueError("Contabilidad no concilia")
    report["risk_audit"]={}
    for sym,g in data.groupby("symbol"):
        ratio=g.stop_usd_per_lot_mt5/g.raw_stop_usd_archive
        report["risk_audit"][sym]=dict(n=len(g),mt5_to_archived_stop_min=ratio.min(),mt5_to_archived_stop_max=ratio.max(),
            max_net_identity_error_usd=g.closure_identity_error.abs().max())
    report["completion_utc"]=datetime.now(UTC).isoformat()
    for name in ("margin.csv","contracts.json"):
        path=OUT/name
        tmp=path.with_suffix(".tmp")
        if name.endswith("csv"): data.to_csv(tmp,index=False)
        else:tmp.write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
        tmp.replace(path)
    print(report["observed_utc"],report["equity"],len(data))


if __name__=="__main__":
    run()
