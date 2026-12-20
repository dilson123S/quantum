"""Persist pre-entry decisions independently of fills or availability of labels."""
from pathlib import Path
import sqlite3
import numpy as np
import pandas as pd
from strategy_lab.signals import generate

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'results'


def main():
    target=OUT/'opportunities.sqlite3'
    con=sqlite3.connect(OUT/'opportunities.build.sqlite3')
    try:
        con.execute('DROP TABLE IF EXISTS opportunities')
        for p in sorted((OUT/'bars').glob('*.pkl')):
            symbol,minutes=p.stem.rsplit('_',1)
            signals=generate(pd.read_pickle(p),symbol,int(minutes),include_rejections=True)
            signals=signals.reset_index(names='at')
            signals['signal_ms']=signals.pop('at').astype('datetime64[ms, UTC]').astype(np.int64)
            signals['session_utc_hour']=pd.to_datetime(signals.signal_ms,unit='ms',utc=True).dt.hour
            signals['origin']='offline_q5'
            signals.to_sql('opportunities',con,if_exists='append',index=False,chunksize=2000)
        con.execute('CREATE UNIQUE INDEX signal_key ON opportunities(symbol,minutes,strategy,signal_ms)')
        print(con.execute('SELECT reason,count(*) FROM opportunities GROUP BY reason').fetchall())
        con.commit()
    finally:
        con.close()
    (OUT/'opportunities.build.sqlite3').replace(target)


if __name__=='__main__':main()
