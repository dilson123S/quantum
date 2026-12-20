import sqlite3
from unittest.mock import patch
import numpy as np
import pandas as pd
from .early_impulse import select,states,early_cycle
from .momentum_study import ROOT


def test_reference_choices_and_abstentions():
    m=pd.DataFrame({'stage':[2,2,4],'spread_r':[.2,.1,.05],'room':[2,1,1],
                    'room_r':[2,1,1],'med_mfe':[.8,.3,1]},index=['ETH','SOL','BTC'])
    assert select(m)==dict(B='ETH',C='BTC',D='SOL',E='ETH',G_adapt='SOL')
    assert select(m.iloc[2:])==dict(B=None,C='BTC',D=None,E=None,G_adapt='BTC')


def test_prefix_matches_full_history():
    r=pd.read_pickle(ROOT/'evolution26/results/archive/BTCUSD_M5.pkl').iloc[:150]
    a,b=states(r.iloc[:-10]),states(r)
    pd.testing.assert_frame_equal(a,b.loc[a.index])
    assert not a[a.early].continuation.any()


def test_empty_feed_is_idempotent():
    with sqlite3.connect(':memory:') as c,patch('evolution26.early_impulse.market_frame',return_value={}):
        early_cycle(c,0,1200)
        early_cycle(c,0,1200)
        assert c.execute('select count(*) from early_episodes').fetchone()[0]==0

def test_learning_counts_time_blocks_and_waits_for_next_30():
    from evolution23.experience import initialize,record,impulse_review
    with sqlite3.connect(':memory:') as db:
        initialize(db)
        def insert(start,end):
            for i in range(start,end):
                for s in ('BTCUSD','ETHUSD'):
                    b=(i+1)*7200000
                    arms={k:dict(net_r=(i%3-1)*j/10) for j,k in enumerate(('early','original','structure','better'))}
                    f=dict(acceleration=.1,velocity=.2,efficiency=.3,pressure_change=0.,prior_compression=.9)
                    record(db,source='impulse_birth',key=f'{s}{b}',origin='prospective_virtual',symbol=s,strategy='early_birth',
                           signal=b,seal=b+1,entry=b+2,end=b+1000,state='MATURE',accepted=False,eligible=True,reason='ancla_2h',
                           version='test',decision='consultative',features=f,pred={},cost={},out=dict(arms=arms))
        insert(0,59);impulse_review(db,10**14)
        assert db.execute('select count(*) from impulse_reviews').fetchone()[0]==0
        insert(59,60);impulse_review(db,10**14);impulse_review(db,10**14)
        insert(60,89);impulse_review(db,10**14)
        assert db.execute('select n from impulse_reviews').fetchall()==[(60,)]
        insert(89,90);impulse_review(db,10**14)
        assert db.execute('select n from impulse_reviews order by n').fetchall()==[(60,),(90,)]

def test_natural_birth_replay_and_common_deadline():
    from .alpha_advisory import schema
    from .feed import mt
    import json
    from types import SimpleNamespace
    bound=3000000;tick=SimpleNamespace(time_msc=bound+100,bid=.75,ask=.751)
    features=pd.Series(dict(early=True,previous='compress',phase='birth',side=1,prior_compression=.6,expansion=1.2,
        acceleration=.2,velocity=.3,efficiency=.4,persistence=2,pressure_change=.05,breakout=1.,displacement=.9,atr=.02,continuation=False))
    with sqlite3.connect(':memory:') as c,patch('evolution26.early_impulse.market_frame',return_value={'XRPUSD':features}),patch.object(mt,'symbol_info_tick',return_value=tick),patch('evolution26.feed.now',side_effect=lambda:tick.time_msc+1):
        schema(c)
        p=dict(geometry={'side':1,'entry':.7511,'stop':.70,'target':.80},bid=.75,ask=.751,risk=.0511,pred={})
        c.execute('insert into alpha_seals values(?,?,?,?,?,?,?,?)',('a',bound,'XRPUSD',1,bound,bound,bound+1,json.dumps(p)))
        early_cycle(c,bound,bound+100)
        for step in (500,1000,2000):
            tick.time_msc=bound+step
            c.execute('insert into alpha_direct values(?,?,?,?,?)',('XRPUSD',tick.time_msc,tick.time_msc,tick.bid,tick.ask))
            early_cycle(c,bound,bound+step)
        assert c.execute('select count(*) from early_episodes').fetchone()[0]==1
        arms=json.loads(c.execute('select arms from early_episodes').fetchone()[0])
        assert arms['early']['seal']<arms['early']['fill']['broker']
        c.execute('insert into alpha_direct values(?,?,?,?,?)',('XRPUSD',bound+3000,bound+3000,.81,.811))
        early_cycle(c,bound,bound+1850000)
        arms=json.loads(c.execute('select arms from early_episodes').fetchone()[0])
        assert arms['early']['outcome']['reason']=='TP' and arms['structure']['net_r']>0
        assert 'fill' not in arms['original']

def test_shared_pick_uses_exact_same_quote():
    from .alpha_advisory import schema
    from .momentum_advisory import seal_menu,fill_menu
    import json
    c=sqlite3.connect(':memory:');schema(c)
    b=1000000;seal=b+100
    with patch('evolution26.momentum_advisory.bundle',return_value=('legacy',{})):
        seal_menu(c,b,b)
        fill={'XRPUSD':dict(status='virtual',broker=seal+1,entry=.75)}
        c.execute('insert into momentum_menus values(?,?,?,?,?)',('legacy',b,seal,json.dumps({'choices':{'A':'XRPUSD'}}),json.dumps(fill)))
        c.execute('insert into momentum_menus values(?,?,?,?,null)',('refs',b,seal,json.dumps({'versions':{'C':'v'},'choices':{'C':'XRPUSD'}})))
        with patch('evolution26.momentum_advisory.mt.symbol_info_tick',side_effect=AssertionError):
            fill_menu(c,b,'refs')
        assert json.loads(c.execute("select fills from momentum_menus where version='refs'").fetchone()[0])==fill
