from types import SimpleNamespace
import numpy as np
from .trajectory_study import labels
SP=dict(point=.001,trade_contract_size=1,trade_stops_level=0,trade_tick_size=.001)
def path(prices,times,side=1):
    risk=SimpleNamespace(side=side,symbol='ETHUSD')
    z=SimpleNamespace(atr=1,hi=101,lo=99)
    return labels(risk,z,np.array(times),np.array(prices)-.01,np.array(prices)+.01,0,
        dict(stop=100-side,target=100+side*1.6),SP,1,(0,0))
def test_first_touch_and_censor():
    y=path([100,100.6,101.8,98],[0,1000,2000,3000])
    assert y['status']=='TP' and y['race50']==1 and y['end']==2000
    y=path([100,99.4,98,102],[0,1000,2000,3000],-1)
    assert y['status']=='TP' and y['r']>0
    y=path([100,102],[0,70000]);assert y['status']=='censored' and 'r' not in y and 'tp' not in y
def test_rollover_and_mid_vs_executable():
    y=path([100,100.01,102],[86398000,86399000,86401000])
    assert y['status']=='TP_carry_unknown' and 'net' not in y
    assert y['seconds_favorable']==1 and y['seconds_costs']==3

import pytest

@pytest.mark.parametrize("sequence",[False,True])
def test_independent_reviews_and_shared_paths(sequence):
    import sqlite3,json
    from evolution23.experience import initialize
    from .trajectory_memory import sync
    db=sqlite3.connect(':memory:');src=sqlite3.connect(':memory:');initialize(db)
    db.execute('create table impulse_reviews(source,version,n,stamp,body,primary key(source,version,n))')
    src.executescript('create table scenario_menus(version,bound,seal,plan,arms,result);create table complement_paths(version,bound,arm,cursor,state,outcome);')
    src.execute('create table alpha_direct(symbol,broker,receipt,bid,ask)')
    ver='precision:trajectory:test';key='ETHUSD/1';arm=key+'/immediate'
    plan=dict(forecasts={key:dict(context={},geometry=dict(stop=99,target=102))},trajectory={key:dict(tp=.4)},picks={p:arm for p in ['P0','P1','P4','T1','T2','T3']})
    if sequence:
        ver='precision:sequence:test'
        plan.update(sequence_context={key:{}},sequence_predictions={'S0':{key:dict(tp=.4)}},
                    picks={p:arm for p in ['P0','P1','P4','S0','S1','S2','S0_wait','S1_wait','S2_wait']})
    def add(i):
        start=(i+1)*7200000
        a={arm:dict(fill=dict(broker=start+10,entry=100.00001,bid=99.99,ask=100.))}
        src.execute('insert into scenario_menus values(?,?,?,?,?,null)',(ver,start,start+1,json.dumps(plan),json.dumps(a)))
        src.execute('insert into complement_paths values(?,?,?,?,?,?)',(ver,start,arm,start+100,'TP',json.dumps(dict(financing='intraday',net_per_lot_before_carry=2.))))
        src.execute('insert into alpha_direct values(?,?,?,?,?)',('ETHUSD',start+100,start+101,102.,102.01))
    for i in range(59):add(i)
    sync(db,src,100*7200000)
    assert db.execute('select count(*) from impulse_reviews').fetchone()[0]==0
    add(59);sync(db,src,100*7200000);sync(db,src,100*7200000)
    assert db.execute('select n from impulse_reviews').fetchall()==[(60,)]
    assert db.execute('select count(*),sum(eligible) from experiences').fetchone()==(60,60)
    for i in range(60,90):add(i)
    sync(db,src,100*7200000)
    assert db.execute('select n from impulse_reviews order by n').fetchall()==[(60,),(90,)]
