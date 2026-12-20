from evolution26.external_flow import decisions,snapshot
import sqlite3
def test_receptions_after_cutoff_are_unavailable():
    c=sqlite3.connect(':memory:')
    c.execute('create table micro_external(symbol,source,received,event,status,value)')
    c.execute("insert into micro_external values('BTCUSD','trades',1001,800,'ok','invalid')")
    assert snapshot(c,'BTCUSD',1000) is None

def test_external_impulse_without_continuation_can_be_sealed():
    k='BTCUSD/1';a=k+'/immediate'
    p=dict(forecasts={k:dict(side=1,symbol='BTCUSD',menu=dict(continuation=False,reversal=False,impulse=True,breakout=False,resumption=False),context={'rejection':0})},precision={'forecasts':{a:{'predictions':{'K2':{'q25':.4,'net_r':-.1}}}}},microstructure={'features':{k:{'q60_move':.5}}})
    op,picks=decisions(p,{'BTCUSD':dict(pressure=.5,book=.2,depth_change=.1)})
    assert op[k]['scenarios']['A_inicio_comprador'] and picks['M2_flujo']==a and picks['K2_direccion'] is None
