"""Bounded offline study. Broker API is used read-only; no imports from order transport here."""
from collections import defaultdict
from pathlib import Path
import json
import numpy as np
import pandas as pd
from .feed import ROOT, CRYPTOS, connected, mt, bars, dt, DAY
from .entry_direction import feature_frames, pressure, path_labels, HORIZONS
from .router import events
from .pricing import bracket, settlement, session_ok
from .market_intelligence import STRATEGIC_SPEC

OUT=ROOT/'evolution23/results/reports/reingenieria_20261210'
START=pd.Timestamp('2026-10-26',tz='UTC')
END=pd.Timestamp('2026-12-10',tz='UTC')
M=60000


def milliseconds(index):
    return index.as_unit('ms').asi8


def quote_tuple(raw):
    if raw is None:return tuple(np.array([]) for _ in range(3))
    ok=(raw['bid']>0)&(raw['ask']>=raw['bid'])
    data=raw[ok]
    if np.any(np.diff(data['time_msc'])<0):data=np.sort(data,order='time_msc')
    return tuple(data[f] for f in ('time_msc','bid','ask'))


def market_data():
    OUT.mkdir(parents=True,exist_ok=True)
    with connected():
        raw={s:bars(s,mt.TIMEFRAME_M5,(START-pd.Timedelta(days=9)).to_pydatetime(),END.to_pydatetime()) for s in CRYPTOS}
        frames=feature_frames(raw)
        for s in CRYPTOS:
            minute=bars(s,mt.TIMEFRAME_M1,(START-pd.Timedelta(days=1)).to_pydatetime(),END.to_pydatetime())
            mom=minute.close.diff(3);mom.index+=pd.Timedelta(minutes=1)
            frames[s]['t1_v3']=mom.reindex(frames[s].index)/frames[s].atr/3
        bysym={s:events(raw[s],s,raw['BTCUSD']) for s in CRYPTOS}
        specs={s:{k:getattr(mt.symbol_info(s),k) for k in STRATEGIC_SPEC} for s in CRYPTOS}
        # Actual per-lot margin at this snapshot; prices scale it in the historical proxy.
        for s,sp in specs.items():
            tick=mt.symbol_info_tick(s); minlot=sp['volume_min']
            sp['margin_per_price_lot']=mt.order_calc_margin(mt.ORDER_TYPE_BUY,s,minlot,tick.ask)/(minlot*tick.ask)
        (OUT/'specs.json').write_text(json.dumps(specs,indent=2))
        features=[];labels=[];economic=[]
        for s in CRYPTOS:
            sp=specs[s];ev=bysym[s]
            menu=defaultdict(list)
            for r in ev.to_dict('records'):menu[int(r['ms'])].append(r)
            for day in pd.date_range(START,END,inclusive='left',freq='D'):
                start=int(day.timestamp()*1000)
                tape=quote_tuple(mt.copy_ticks_range(s,dt(start-M),dt(start+DAY+124*M),mt.COPY_TICKS_ALL))
                t,b,a=tape
                if not len(t):continue
                sub=frames[s].loc[day:day+pd.Timedelta(days=1)-pd.Timedelta(seconds=1)]
                for stamp,row in sub.iterrows():
                    bound=int(stamp.timestamp()*1000)
                    if bound%(15*M) and bound not in menu:continue
                    if bound+123*M>int(END.timestamp()*1000) or not np.isfinite(row.atr) or row.atr<=0:continue
                    anchor=bound+3*M
                    hist=pressure(tape,bound)
                    features.append(dict(symbol=s,bound=bound,**row.to_dict(),**hist))
                    for h in HORIZONS:
                        y=path_labels(tape,anchor,h,row.atr,sp['point'])
                        if y:labels.append(dict(symbol=s,bound=bound,h=h,**y))
                    if bound not in menu or not session_ok(bound):continue
                    # Research mark at 120 min for all open brackets. Do not cross financing.
                    if dt(anchor+120*M).hour>=21:continue
                    i,j=np.searchsorted(t,[anchor,anchor+120*M])
                    if j>=len(t) or i>=j or t[i]-anchor>10000 or t[j]-anchor-120*M>10000 or np.diff(t[i:j+1]).max()>M:continue
                    for f in menu[bound]:
                        for scale,lag in ((1.,0),(1.5,0),(2.,0),(1.,15000)):
                            k=np.searchsorted(t,anchor+lag)
                            if t[k]-anchor-lag>10000:continue
                            g=bracket(f,b[k],a[k],sp,scale)
                            if not g:continue
                            out=settlement(g,t[k:j+1],b[k:j+1],a[k:j+1],anchor+120*M,sp,scale)
                            economic.append(dict(symbol=s,bound=bound,arm=f['arm'],side=f['side'],family=f['strategy'],
                                minutes=f['minutes'],context=f['context'],atr=f['atr'],scale=scale,lag=lag,
                                entry=g['entry'],risk=g['unit'],**out))
            print(s,len(features),len(labels),len(economic),flush=True)
        for name,data in [('features',features),('labels',labels),('natural',economic)]:
            pd.DataFrame(data).to_pickle(OUT/(name+'.pkl'))


if __name__=='__main__':market_data()

