"""Read-only MT5 feed, contract inventory and immutable research parameters."""
from contextlib import closing,contextmanager
from datetime import datetime,UTC,timedelta
from pathlib import Path
import json, math, os,time
import numpy as np
import pandas as pd
import MetaTrader5 as mt
from evolution.demo_live import authority
from evolution22.status import readonly

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"evolution26/results"
CRYPTOS=("BTCUSD","ETHUSD","SOLUSD","XRPUSD")
SYNTH=("Range Break 100 Index","Range Break 200 Index","Volatility 10 Index","Volatility 25 Index","Volatility 50 Index","Step Index")
TRAD=("EURUSD","GBPUSD","USDJPY","XAUUSD","XAGUSD","US Tech 100","US SP 500","Wall Street 30")
GROUPS={"Range Break","Step Indices","Skewed Step","Trek Indices","Multi Step Indices","Volatility Indices","DEX Indices",
        "Crash Boom Indices","Crash Boom Flip Indices","Volatility Crash/Boom Indices","Drift Switching Indices",
        "Volatility Switch Indices","Jump Indices","Exponential Growth Indices","Laddered Volatility Indices","Snap Indices"}
START=pd.Timestamp("2026-10-09",tz="UTC")
END=pd.Timestamp("2026-12-04",tz="UTC")
DAY=86400000
FEE_RATE=.00015 # conservative round-trip notional assumption; actual per-symbol invoice may differ
def now():return time.time_ns()//1000000
def dt(ms):return datetime.fromtimestamp(ms/1000,UTC)
def publish(name,data):
    p=OUT/name;tmp=p.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data,default=str,allow_nan=False,ensure_ascii=False,indent=1),encoding="utf8");tmp.replace(p)
@contextmanager
def connected():
    if not mt.initialize(timeout=6000):raise RuntimeError(str(mt.last_error()))
    try:
        with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as c:authority(c,mt,execution=False)
        yield
    finally:mt.shutdown()
def bars(symbol,tf,lo,hi):
    a=mt.copy_rates_range(symbol,tf,lo,hi)
    if a is None or not len(a):return pd.DataFrame()
    d=pd.DataFrame(a).drop_duplicates("time").sort_values("time")
    d.index=pd.to_datetime(d.time,unit="s",utc=True)
    return d
def catalog():
    equity=mt.account_info().equity
    at=datetime.now(UTC)
    deals=mt.history_deals_get(at-timedelta(days=365),at)
    fields="path description trade_mode trade_calc_mode trade_exemode filling_mode order_mode order_gtc_mode volume_min volume_max volume_step volume_limit trade_contract_size trade_tick_size trade_tick_value_profit trade_tick_value_loss point digits trade_stops_level trade_freeze_level currency_profit currency_margin swap_mode swap_long swap_short swap_rollover3days".split()
    result=[]
    for s in mt.symbols_get():
        group=s.path.split(chr(92))[0]
        if group not in GROUPS|{"Crypto","Basket Indices"}:continue
        row={k:getattr(s,k) for k in fields};row.update(symbol=s.name,group=group,selected=s.name in CRYPTOS+SYNTH)
        h=bars(s.name,mt.TIMEFRAME_H1,at-timedelta(days=15),at-timedelta(hours=1))
        if len(h):
            row.update(h1_bars_15d=len(h),observed_weekend_hours=int((h.index.dayofweek>=5).sum()),
                historical_spread_median_points=float(h.spread.median()),max_h1_gap_hours=h.index.to_series().diff().max().total_seconds()/3600 if len(h)>1 else None)
        q=mt.symbol_info_tick(s.name);v=s.volume_min
        if q and 0<q.bid<=q.ask and len(h)>25:
            dist=max(float((h.high-h.low).tail(24).median())*1.5,(s.trade_stops_level+1)*s.point,q.ask-q.bid+s.trade_tick_size)
            sl=math.floor((q.ask-dist)/s.trade_tick_size)*s.trade_tick_size
            risk=mt.order_calc_profit(mt.ORDER_TYPE_BUY,s.name,v,q.ask,sl)
            spread=mt.order_calc_profit(mt.ORDER_TYPE_BUY,s.name,v,q.ask,q.bid)
            margin=mt.order_calc_margin(mt.ORDER_TYPE_BUY,s.name,v,q.ask)
            row.update(quote_ms=q.time_msc,age_ms=now()-q.time_msc,bid=q.bid,ask=q.ask,margin_min_usd=margin,
                stop_loss_min_usd=-risk if risk is not None else None,spread_min_usd=-spread if spread is not None else None)
            if row['age_ms']>=0 and row['age_ms']<180000 and risk is not None and margin is not None and margin>0 and s.currency_profit=="USD":
                estimate=-risk+v*s.trade_contract_size*(q.ask*FEE_RATE+2*s.point)
                row.update(probe_reserve_usd=estimate,within_005=estimate<=equity*.0005 and margin<=mt.account_info().margin_free,
                    within_010=estimate<=equity*.001 and margin<=mt.account_info().margin_free)
        observed=[d for d in (deals or ()) if d.symbol==s.name and d.volume>0 and d.type in (0,1)]
        row.update(deal_count=len(observed),observed_commission_and_fee=sum(d.commission+d.fee for d in observed) if observed else None)
        result.append(row)
        if len(result)%10==0:publish("catalog.partial.json",result)
    publish("catalog.json",dict(utc=at.isoformat(),equity=equity,contracts=result))
if __name__=="__main__":
    with connected():catalog()
