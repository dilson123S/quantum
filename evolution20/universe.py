"""Contract screen on the connected demo. No symbol selection or trade requests."""
from datetime import datetime,UTC,timedelta
import MetaTrader5 as mt
import numpy as np
import pandas as pd
import json
from .rules import OUT
SYMBOLS=("US Tech 100","US SP 500","Wall Street 30","US Small Cap 2000","Germany 40","Europe 50",
 "Japan 225","Hong Kong 50","EURUSD","GBPUSD","USDJPY","AUDUSD","EURGBP","CADJPY","XAUUSD","XAGUSD","XPTUSD","US Oil","UK Brent Oil","NGAS")
def run():
    if not mt.initialize():raise RuntimeError(mt.last_error())
    try:
        acct=mt.account_info()
        if acct.server!="Deriv-Demo" or acct.trade_mode!=mt.ACCOUNT_TRADE_MODE_DEMO:raise ValueError("demo required")
        now=datetime.now(UTC); listed=mt.symbols_get()
        deals=mt.history_deals_get(now-timedelta(days=90),now)
        (OUT/"catalogue.json").write_text(json.dumps([dict(symbol=x.name,path=x.path) for x in listed],indent=1))
        rows=[];returns={}
        for name in SYMBOLS:
            s=mt.symbol_info(name)
            if s is None:continue
            rates=mt.copy_rates_range(name,mt.TIMEFRAME_H1,now-timedelta(days=30),now-timedelta(hours=1))
            row=dict(symbol=name,path=s.path,min_lot=s.volume_min,step=s.volume_step,swap_long=s.swap_long,swap_short=s.swap_short,swap_mode=s.swap_mode,commission="unknown without matched deals")
            matched=[x for x in (deals or ()) if x.symbol==name and x.type in (mt.DEAL_TYPE_BUY,mt.DEAL_TYPE_SELL) and x.volume>0]
            row["observed_deals"]=len(matched)
            if matched:
                row["commission"]="observed average USD per executed lot, one side"
                row["commission_fee_usd_per_lot"]=-sum(x.commission+x.fee for x in matched)/sum(x.volume for x in matched)
            arr=[]
            for days,h in [(1,2),(2,10),(3,15)]:
                start=(now-timedelta(days=days)).replace(hour=h,minute=0,second=0,microsecond=0)
                ticks=mt.copy_ticks_range(name,start,start+timedelta(minutes=30),mt.COPY_TICKS_ALL)
                if ticks is not None and len(ticks):
                    arr.append(pd.DataFrame(ticks)[["time_msc","bid","ask"]])
            if arr:
                tape=pd.concat(arr);valid=tape[(tape.ask>=tape.bid)&(tape.bid>0)]
                row.update(sample_ticks=len(tape),valid_ticks=len(valid),median_spread=(valid.ask-valid.bid).median(),
                    ticks_per_sample_min=len(valid)/90)
            if rates is not None and len(rates)>24:
                bars=pd.DataFrame(rates).set_index("time");returns[name]=np.log(bars.close).diff().where(bars.index.to_series().diff()==3600)
                distance=(bars.high-bars.low).tail(24).mean()*1.25;px=bars.close.iloc[-1]
                loss=mt.order_calc_profit(mt.ORDER_TYPE_BUY,name,s.volume_min,px,px-distance)
                row.update(h1_bars=len(bars),hours_utc_observed=sorted(set(pd.to_datetime(bars.index,unit="s",utc=True).hour)),range_h1_stop=distance,
                    min_stop_usd=abs(loss) if loss is not None else None,margin_min_usd=mt.order_calc_margin(mt.ORDER_TYPE_BUY,name,s.volume_min,px),
                    fits_before_cost=loss is not None and abs(loss)<=acct.equity*.001)
            rows.append(row)
        pd.DataFrame(returns).corr(min_periods=60).to_csv(OUT/"correlations.csv")
        pd.DataFrame(rows).to_csv(OUT/"universe.csv",index=False)
    finally:mt.shutdown()
if __name__=="__main__":run()
