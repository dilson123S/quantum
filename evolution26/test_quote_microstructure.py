import numpy as np
from evolution26.quote_microstructure import measurements

def test_quotes_after_cutoff_cannot_change_sealed_features():
    t=np.arange(0,325000,1000);b=100+t/1e6;a=b+.01
    r=measurements(t,b,a,310000,1)
    b[t>310000]=900
    assert r==measurements(t,b,a,310000,1)
    assert r['q5_up']==1 and r['q5_down']==0

def test_silence_staleness_and_coverage_are_separate():
    t=np.array([0,1000,400000]);p=np.ones(3)
    r=measurements(t,p,p,9000,-1)
    assert r['q5_silent']==1 and r['q5_stale']==0
    r=measurements(t,p,p,21000,-1)
    assert r['q5_stale']==1 and 'q5_move' not in r
    assert r['q300_missing']==1

def test_external_review_waits_for_sixty_independent_anchors():
    import json,sqlite3
    from evolution23.scenario_memory import review_external
    db=sqlite3.connect(':memory:');src=sqlite3.connect(':memory:')
    db.execute('create table experiences(source,version,eligible,end_ms,sealed_ms,signal_ms,cost,features,prediction,outcome)')
    db.execute('create table impulse_reviews(source,version,n,at,model,primary key(source,version,n))')
    src.execute('create table micro_external(symbol,source,received,status,value,event)')
    sources=dict(depth=dict(bid=100,ask=101,bid_size10=1,ask_size10=2),funding=dict(fundingRate=.00001),oi=dict(oiUsd=300000),perp=dict(bidPx=101,askPx=102),trades=dict(aggressive_buy=10,aggressive_sell=3))
    key='BTCUSD/1'
    for i in range(60):
        seal=(i+1)*7200000
        for s,v in sources.items():src.execute('insert into micro_external values(?,?,?,?,?,?)',('BTCUSD',s,seal,'ok',json.dumps(v),seal-200))
        market={key:dict(v=.1,acc=.02,eff=.4,room=.6,spread_r=.08)}
        pred=dict(picks={'A':key+'/immediate'},microstructure=dict(external_receipts={'BTCUSD':dict.fromkeys(sources,seal)},features={key:dict(q60_move=.4,q60_rv=1,q60_rate=1,q60_persist=.4)}))
        out=dict(results={'A':dict(state='sampled_direct',net_r=.1)},general_market_labels={'5':{key:dict(state='market_label',direction=i%2)}})
        db.execute('insert into experiences values(?,?,?,?,?,?,?,?,?,?)',('quote_microstructure','v',1,seal+3600000,seal,seal,json.dumps({'quote':{key:[100,101]}}),json.dumps({'market':market}),json.dumps(pred),json.dumps(out)))
        if i==58:
            review_external(db,src,10**12)
            assert db.execute('select count(*) from impulse_reviews').fetchone()[0]==0
    review_external(db,src,10**12);review_external(db,src,10**12)
    rows=db.execute('select n,model from impulse_reviews').fetchall()
    assert len(rows)==1 and rows[0][0]==60 and set(json.loads(rows[0][1])['models'])=={'base','M1','M2','M3'}
