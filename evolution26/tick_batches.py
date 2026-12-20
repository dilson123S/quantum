"""Incremental MT5 history batches, isolated from account-side direct quotes and fills."""
import io,zlib
import numpy as np
from .feed import dt,now,mt,CRYPTOS

def recover(c,at):
    c.execute("""create table if not exists sequence_tick_batches(symbol text,first_ms integer,last_ms integer,
        receipt integer,source text,n integer,repeats integer,data blob,primary key(symbol,first_ms))""")
    for s in CRYPTOS:
        prev=c.execute('select last_ms from sequence_tick_batches where symbol=? order by first_ms desc limit 1',(s,)).fetchone()
        start=prev[0]+1 if prev else at-60000
        # A short settlement delay; cursor marks the requested interval, including successful empty responses.
        end=min(at-2500,start+59999)
        if end-start<5000:continue
        a=mt.copy_ticks_range(s,dt(start),dt(end+1),mt.COPY_TICKS_ALL);received=now()
        if a is None:continue
        a=a[(a['time_msc']>=start)&(a['time_msc']<=end)]
        buf=io.BytesIO();np.save(buf,a,allow_pickle=False)
        repeats=len(a)-len(np.unique(a)) if len(a) else 0
        c.execute('insert or ignore into sequence_tick_batches values(?,?,?,?,?,?,?,?)',(s,start,end,received,'mt5_history_at_receipt',len(a),repeats,zlib.compress(buf.getvalue(),3)))
