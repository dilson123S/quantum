from .opportunity_discovery import assess,phase

def test_independent_sides_and_missing_flow():
    base=dict(symbol='ETHUSD',compression=.6,age=0,distance=0,v=.5,acc=.2,eff=.6,bos=1,body=.5,room=1,stage=2,rejection=0,continuation=False,impulse=True,reversal=False,breakout=True,resumption=False)
    rows={'ETHUSD/1':dict(base,side=1),'ETHUSD/-1':dict(base,side=-1,impulse=False,breakout=False,bos=0,v=-.5)}
    op,picks=assess(rows,{'1':{'net_r':.1},'-1':{'net_r':-.1}}, {})
    assert picks['A']=='ETHUSD/1' and picks['joint']=='ETHUSD/1' and picks['F'] is None
    assert op['ETHUSD/-1']['phase']=='S1'
    assert not op['ETHUSD/-1']['mechanisms']['A']
