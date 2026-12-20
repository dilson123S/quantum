import json,sqlite3
from evolution26 import k2_validation
from evolution26 import quote_microstructure as micro
from evolution26.scenario_advisory import schema

def test_current_transaction_adds_unselected_arm_and_preserves_original(monkeypatch):
    db=sqlite3.connect(':memory:');schema(db)
    plan={'forecasts':{'BTCUSD/1':{'menu':{'continuation':True},'context':{'spread_r':.2}},
                       'XRPUSD/1':{'menu':{'continuation':True},'context':{'spread_r':.1}}},'picks':{'K2':'BTCUSD/1/immediate'}}
    def seal(c,b):
        c.execute('insert or ignore into scenario_menus values(?,?,?,?,?,null)',('precision:micro:x',b,123,json.dumps(plan),json.dumps({'BTCUSD/1/immediate':{'trigger':123}})))
    monkeypatch.setattr(micro,'observe',seal)
    k2_validation.observe(db,10);k2_validation.observe(db,10)
    raw,arms=db.execute('select plan,arms from scenario_menus').fetchone()
    assert json.loads(raw)['picks']==plan['picks']
    assert json.loads(raw)['economic_audit']['cheap']=='XRPUSD/1/immediate'
    assert json.loads(arms)['XRPUSD/1/immediate']=={'trigger':123}
    assert k2_validation.daily(db,0,1000)==dict(menus=1,multi=1,pending=1,rows=[])

def test_mature_virtual_leg_uses_direct_quotes_and_contractual_book(monkeypatch):
    db=sqlite3.connect(':memory:');schema(db)
    db.execute('create table alpha_direct(symbol,broker,receipt,bid,ask)')
    key='BTCUSD/1/immediate';seal=18000000
    geo=dict(side=1,stop=49000,target=51600,entry=50000,mid=50000,fee=7.5)
    fill=dict(broker=seal+2000,receipt=seal+2100,entry=50000,bid=49999,ask=50000)
    arm=dict(fill=fill,state='sampled_direct',net_r=.01,outcome=dict(end=seal+1800000,net=10))
    p=dict(picks={'K2':key},forecasts={'BTCUSD/1':dict(geometry=geo)},economic_audit=dict(candidates=['BTCUSD/1'],cheap=key))
    db.execute('insert into scenario_menus values(?,?,?,?,?,?)',('precision:micro:test',seal,seal,json.dumps(p),json.dumps({key:arm}),'{}'))
    db.executemany('insert into alpha_direct values(?,?,?,?,?)',[('BTCUSD',t,t,50010,50011) for t in range(seal+3000,seal+1810000,5000)])
    day=k2_validation.daily(db,seal,seal+86400000)
    assert len(day['rows'])==2 and day['rows'][0][1:4]==[1,1,.01]
    assert day['rows'][0][-2]==1 and day['rows'][0][-1]>0
