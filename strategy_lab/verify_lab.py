from pathlib import Path
import hashlib
import json
import sqlite3
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'results'


def verify():
    df=pd.read_pickle(OUT/'trades.pkl')
    keys=['strategy','minutes','symbol','cost']
    assert len(df)>0 and not df.duplicated(keys+['signal_ms']).any()
    assert set(df.cost)=={1.,1.25,1.5,2.}
    assert set(df.minutes)=={15,30}
    assert df.strategy.nunique()==11 and df.symbol.nunique()==8
    assert ((df.exit_ms>=df.fill_ms)&(df.fill_ms>=df.signal_ms)&(df.fill_ms-df.signal_ms<180000)).all()
    assert np.isfinite(df[['net','r','risk','entry_price','exit_price','mfe_r','mae_r']]).all().all()
    assert np.allclose(df.net,df.gross-df.fee-df.spread-df.slip+df.swap)
    assert np.allclose(df.r,df.net/df.risk) and (df.risk<=.0025*df.initial_balance+1.e-7).all()
    g=df.sort_values('signal_ms').groupby(keys)
    assert (g.exit_ms.shift().fillna(0)<df.sort_values('signal_ms').signal_ms).all()
    base=df[df.cost==1]
    con=sqlite3.connect((OUT/'strategy_memory.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
    assert con.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert con.execute('SELECT COUNT(*) FROM shadow_experiences').fetchone()[0]==len(base)
    con.close()
    mc=pd.read_csv(OUT/'block_monte_carlo.csv')
    assert len(mc)==88 and (mc.replications==10000).all()
    result=dict(strategy_timeframes=22,cost_scenarios=4,mc_rows=len(mc),mc_per_row=10000,
                reconciled_trade_rows=len(df),base_labels=len(base),all_checks_passed=True)
    (OUT/'checks.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    return result


if __name__=='__main__':print(verify())
