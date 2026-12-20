"""Bounded direct MT5 coverage and two-sided contract checks for the full inventory."""
from .feed import OUT,connected,dt,mt,np,pd,json,now
def main():
    rows=[]
    with connected():
        for item in json.loads((OUT/"catalog.json").read_text(encoding="utf8"))["contracts"]:
            s=item["symbol"];v=item["volume_min"];q=mt.symbol_info_tick(s)
            if not q or q.bid<=0:rows.append(dict(symbol=s,status="no quote"));continue
            until=q.time_msc
            ticks=mt.copy_ticks_range(s,dt(until-600000),dt(until+1),mt.COPY_TICKS_ALL)
            rates=mt.copy_rates_from_pos(s,mt.TIMEFRAME_H1,1,2048)
            row=dict(symbol=s,asof_ms=now(),last_tick_ms=until,age_ms=now()-until,h1_bars_returned=len(rates) if rates is not None else 0)
            if rates is not None and len(rates):
                row["first_sample_h1_utc"]=dt(int(rates["time"][0])*1000).isoformat()
                dist=max(np.median((rates["high"]-rates["low"])[-24:])*1.5,(item["trade_stops_level"]+1)*item["point"],q.ask-q.bid+item["trade_tick_size"])
                for side,entry in ((mt.ORDER_TYPE_BUY,q.ask),(mt.ORDER_TYPE_SELL,q.bid)):
                    label="buy" if side==mt.ORDER_TYPE_BUY else "sell"
                    step=item["trade_tick_size"];stop=(np.floor((entry-dist)/step) if label=="buy" else np.ceil((entry+dist)/step))*step
                    row[label+"_pnl_at_stop"]=mt.order_calc_profit(side,s,v,entry,stop)
                    row[label+"_margin"]=mt.order_calc_margin(side,s,v,entry)
            if ticks is not None:
                valid=ticks[(ticks["ask"]>=ticks["bid"])&(ticks["bid"]>0)];row["ticks_10min_ending_last_quote"]=len(valid)
                if len(valid)>1:
                    row["max_gap_ms"]=int(np.diff(valid["time_msc"]).max())
                    row["median_spread"]=float(np.median(valid["ask"]-valid["bid"]))
            rows.append(row)
    pd.DataFrame(rows).to_csv(OUT/"catalog_coverage.csv",index=False)
if __name__=="__main__":main()
