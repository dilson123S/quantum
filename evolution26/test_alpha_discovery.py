import sqlite3,json
import numpy as np
from evolution26.alpha_discovery import barrier
from evolution26.alpha_advisory import schema,mature
from evolution.demo_live import CRYPTO
from evolution26.alpha_discovery import OUT

def test_suspension():
    record=json.loads((OUT/'suspension.json').read_text());c=sqlite3.connect(':memory:')
    c.executescript('create table controls(key);create table intents(candidate);'+record['trigger'])
    c.execute("insert into controls values('crypto_original_pullback_paused')")
    for a in list(CRYPTO)+['XAUUSD/pullback/M15','US Tech 100/mean_reversion/M30']:
        try:c.execute('insert into intents values(?)',(a,))
        except sqlite3.IntegrityError:assert a in record['blocked']
        else:assert a not in record['blocked']
    c.execute(record['rollback']);c.execute('insert into intents values(?)',(record['blocked'][0],))
def test_path_ambiguity_and_expiry():
    assert barrier(np.array([3,3]),np.array([1,-1]),.25)==2
    assert barrier(np.array([3,4]),np.array([0,.05]),.25)==0
    assert barrier(np.array([3,4]),np.array([-.3,.5]),.25)==-1
def test_gap_and_idempotence():
    c=sqlite3.connect(':memory:');schema(c)
    cfg=dict(risk=1,fee_price=.01,point=.01,geometry=dict(stop=99,target=101.6,mid=100,entry=100.1))
    c.execute('insert into alpha_seals values(?,?,?,?,?,?,?,?)',('x',0,'BTC',1,1,2,3,json.dumps(cfg)))
    for at in range(1000,61100,1000):c.execute('insert into alpha_direct values(?,?,?,?,?)',('BTC',at,at+2,100.4,100.6))
    mature(c,'x',200000);mature(c,'x',200000)
    assert list(c.execute('select h,state from alpha_labels order by h'))==[(1,'sampled_direct')]
    mature(c,'x',201000)
    assert c.execute('select state from alpha_labels where h=3').fetchone()[0]=='gap'

def test_state_and_features_are_prefix_invariant():
    from evolution26.alpha_discovery import sequence
    from evolution26.test_entry_direction import sample
    import pandas as pd
    bars=sample(350);prefix=sequence(bars.iloc[:290]);full=sequence(bars)
    pd.testing.assert_frame_equal(prefix,full.loc[prefix.index])
