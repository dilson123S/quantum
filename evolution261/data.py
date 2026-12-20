"""Frozen inputs of the two-specialist study; original archives remain read-only."""
from pathlib import Path
import json,hashlib
from functools import lru_cache
from evolution26 import archive,labels
from evolution26.feed import OUT as OLD,END,TRAD,DAY,dt,mt,connected,bars,pd,np,now
from evolution26.validation import SPEC,MS,STOP
OUT=Path(__file__).resolve().parent/"results"
PAIR=("SOLUSD","XRPUSD")
KS=(1.,1.25,1.5,2.)
FINAL=STOP+DAY
def save(name,data):
    p=OUT/name;t=p.with_suffix(".tmp");t.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=1),encoding="utf8");t.replace(p)
@lru_cache(20)
def frame(s):
    base=labels.frames(s)
    extra=pd.read_pickle(OUT/"archive"/(s+".pkl"))
    return pd.concat([base[base.index<END],extra])
@lru_cache(16)
def extra_tape(sym):
    with np.load(OUT/"archive"/f"{sym}_{STOP}.npz") as a:return a["t"]+STOP,a["b"],a["a"]
def tape(sym,d):
    return extra_tape(sym) if d==STOP else labels.tape(sym,d)
def ticks(sym,lo,hi):
    parts=[]
    for day in range(lo//DAY*DAY,hi+1,DAY):
        arr=tape(sym,day)
        if arr is None:continue
        i,j=arr[0].searchsorted([lo,hi+1])
        if i<j:parts.append(tuple(v[i:j] for v in arr))
    if parts:return tuple(np.concatenate(x) for x in zip(*parts))
def acquire():
    archive.STORE=OUT/"archive"
    with connected():
        acct=mt.account_info()
        deals=mt.history_deals_get(dt(now()-365*DAY),dt(now()))
        if deals is None:raise RuntimeError(mt.last_error())
        save("cost_evidence.json",dict(equity=acct.equity,server=acct.server,observed_ms=now(),symbols={s:dict(deals=sum(d.symbol==s and d.volume>0 for d in deals),spread=mt.symbol_info(s).spread,swap_long=mt.symbol_info(s).swap_long,swap_short=mt.symbol_info(s).swap_short,roundtrip_assumption=.00015) for s in PAIR}))
        for s in (*PAIR,"BTCUSD","ETHUSD",*TRAD):
            archive.tickday(s,END)
            a=bars(s,mt.TIMEFRAME_M5,dt(STOP),dt(FINAL-1))
            if a.empty:raise RuntimeError(s)
            a.to_pickle(archive.STORE/(s+".pkl"))
if __name__=="__main__":acquire()
