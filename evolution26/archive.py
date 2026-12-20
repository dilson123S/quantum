"""Cache real MT5 executable ticks and bars once; record missing intervals explicitly."""
import argparse,os
from concurrent.futures import ThreadPoolExecutor
from .feed import *
STORE=OUT/"archive"
STORE.mkdir(exist_ok=True)
def tickday(s,start):
    t=int(start.timestamp()*1000);path=STORE/f"{s}_{t}.npz"
    if path.exists():return
    chunks=[]
    for offset in range(0,24,6):
        lo=t+offset*3600000;hi=lo+6*3600000
        raw=mt.copy_ticks_range(s,dt(lo),dt(hi),mt.COPY_TICKS_ALL)
        if raw is None:raw=mt.copy_ticks_range(s,dt(lo),dt(hi),mt.COPY_TICKS_ALL)
        if raw is None:raise RuntimeError((s,dt(lo),mt.last_error()))
        good=(raw["bid"]>0)&(raw["ask"]>=raw["bid"])&(raw["time_msc"]>=lo)&(raw["time_msc"]<hi)
        chunks.append(raw[good][['time_msc','bid','ask']])
    a=np.concatenate(chunks);tmp=path.with_suffix('.tmp.npz')
    if len(a) and np.any(np.diff(a['time_msc'])<0):raise ValueError('out of order')
    np.savez_compressed(tmp,t=a['time_msc']-t,b=a['bid'],a=a['ask']);tmp.replace(path)
def get(s):
    df=bars(s,mt.TIMEFRAME_M5,(START-pd.Timedelta(days=7)).to_pydatetime(),END.to_pydatetime())
    if df.empty:raise ValueError(s)
    df.to_pickle(STORE/(s+"_M5.pkl"))
    fail=[]
    for day in pd.date_range(START,END,inclusive='left'):
        try:tickday(s,day)
        except RuntimeError as exc:fail.append(str(exc))
    publish(s+"_gaps.json",fail)
    print(s,flush=True)
if __name__=='__main__':
    with connected():
        with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(get,SYNTH+CRYPTOS))
