import json
import sqlite3
from .complementary import portfolios
from .complement_tracking import follow

def test_reference_precedence_and_exclusive():
    x={k:k for k in ['A','B','C','D','E','F','joint']}
    full=portfolios('k','t',x)
    assert full['P7']=='t' and all(full[f'P{i}']=='k' for i in (1,2,3,4,5,6,8))
    assert list(portfolios(None,None,x).values())==[None,None,'A','C','D','B','F','joint','joint']

def test_cross_midnight_first_touch_and_gap():
    c=sqlite3.connect(':memory:')
    c.executescript('create table scenario_menus(version,bound,seal,plan,arms,result);create table alpha_direct(symbol,broker,receipt,bid,ask);')
    fill=dict(broker=86395000,entry=100,mid=100)
    plan=dict(forecasts={'ETHUSD/1':dict(geometry=dict(stop=90,target=110))},picks={'P1':'ETHUSD/1/immediate'})
    c.execute('insert into scenario_menus values(?,?,?,?,?,null)',('precision:complement:test',0,86393000,json.dumps(plan),json.dumps({'ETHUSD/1/immediate':dict(fill=fill)})))
    c.execute("insert into alpha_direct values('ETHUSD',86401000,86401000,111,112)")
    follow(c,86402000);follow(c,86403000)
    state,details=c.execute('select state,outcome from complement_paths').fetchone()
    assert state=='TP' and json.loads(details)['financing']=='unverified_rollover'
    assert c.execute('select count(*) from complement_paths').fetchone()[0]==1
    c.execute('delete from complement_paths');c.execute('update alpha_direct set broker=86420000,receipt=86420000')
    follow(c,86422000);assert c.execute('select state from complement_paths').fetchone()[0]=='gap'
