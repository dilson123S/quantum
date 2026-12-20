import sqlite3,json
import numpy as np
import pytest
from .scenario_study import classify,simulate,SPEC
from .scenario_model import predict,XCOL,HS,frozen
from .scenario_advisory import schema,advance,outlooks

def test_forecasts_have_valid_geometry():
    x=dict.fromkeys(XCOL,.1);x.update(stage=4,family='continuation')
    f=predict([x])[0]
    prev=0
    for h in HS:
        z=f['horizons'][h]
        assert sum(z['p'].values())==pytest.approx(1)
        assert 0<=prev<=z['tp']<=1 and z['mae']<=0<=z['mfe']
        prev=z['tp']
    assert 'immediate' in f['actions']
    assert classify(np.array([0,.3,-.4]),True,2)=='failed_break'
    assert classify(np.array([0,-.4,.6]),False,1)=='dip_resume'

def test_no_signal_settlement_and_restart():
    with sqlite3.connect(':memory:') as c:
        schema(c);schema(c)
        c.execute('create table alpha_direct(symbol,broker,receipt,bid,ask)')
        plan={'forecasts':{},'picks':{'H':None},'contract_rejections':{}}
        c.execute('insert into scenario_menus values(?,?,?,?,?,null)',('v',1,4,json.dumps(plan),'{}'))
        for _ in range(2):
            advance(c,4000000);outlooks(c,4000000)
        assert json.loads(c.execute('select result from scenario_menus').fetchone()[0])['H']['state']=='wait'
        assert c.execute('select count(*) from scenario_outlooks').fetchone()[0]==4

def test_lock_rollback(tmp_path):
    file=tmp_path/'virtual.db'
    with sqlite3.connect(file,timeout=.05) as a,sqlite3.connect(file,timeout=.05) as b:
        schema(a);a.commit();a.execute('begin immediate')
        with pytest.raises(sqlite3.OperationalError):b.execute('begin immediate')
        a.rollback()
        with pytest.raises(RuntimeError),b:
            b.execute("insert into scenario_menus values('v',1,2,'{}','{}',null)")
            raise RuntimeError()
        assert a.execute('select count(*) from scenario_menus').fetchone()[0]==0

def test_direct_settle_uses_first_covered_exit_only():
    g=dict(side=1,entry=.751,stop=.74,target=.76,mid=.75)
    f=dict(symbol='XRPUSD',side=1,geometry=g,risk=.011,context={'stage':1},menu={'breakout':False})
    plan=dict(forecasts={'XRPUSD/1':f},picks={'A':'XRPUSD/1/immediate','J':'XRPUSD/1/immediate'})
    fill=dict(entry=.751,broker=20000,receipt=20001,mid=.75)
    arms={'XRPUSD/1/immediate':{'trigger':19000,'fill':fill}}
    for delay,state in [(500,'sampled_direct'),(15500,'gap')]:
        with sqlite3.connect(':memory:') as c:
            schema(c);c.execute('create table alpha_direct(symbol,broker,receipt,bid,ask)')
            c.execute('insert into scenario_menus values(?,?,?,?,?,null)',('v',1,19000,json.dumps(plan),json.dumps(arms)))
            c.execute('insert into alpha_direct values(?,?,?,?,?)',('XRPUSD',20000+delay,20001+delay,.77,.78))
            advance(c,2100000);advance(c,2100000)
            out=json.loads(c.execute('select result from scenario_menus').fetchone()[0])
            assert out['J']==out['A'] and out['A']['state']==state

def test_new_review_threshold_uses_actual_blocks():
    from evolution23.experience import initialize,record,impulse_review
    from evolution23.scenario_memory import sync
    with sqlite3.connect(':memory:') as db,sqlite3.connect(':memory:') as src:
        initialize(db);impulse_review(db,0);schema(src)
        for i in range(90):
            b=i*7200000
            record(db,source='scenario_selection',key=str(i),origin='prospective_virtual',symbol='CRYPTO',strategy='scenario_entry',
                signal=b,seal=b+1,entry=None,end=b+4000000,state='MATURE',accepted=False,eligible=True,reason='test',version='v',
                decision='consultative',features={'market':{'x':{'stage':2,'spread_r':.1,'early':0}}},pred={},cost={},
                out={'delta_r':dict(A=0,D=.1,H=.03,I=-.1,J=.04)})
            if i+1 in (59,60,89,90):
                sync(db,src,10**15)
                tests=db.execute("select n from impulse_reviews where source='scenario_selection' order by n").fetchall()
                assert tests==([] if i==58 else [(60,)] if i<89 else [(60,),(90,)])

def test_complete_market_seal_is_idempotent_and_distinguishes_market_from_entries():
    from types import SimpleNamespace
    from unittest.mock import patch
    import pandas as pd
    from . import scenario_advisory as a
    from .alpha_advisory import schema as alpha_schema
    from .scenario_study import CRYPTOS
    b=3000000
    r=pd.Series(dict(atr=1.,price=100.,lo=99.,hi=101.,v3=.15,v12=.2,a3=.1,v1=.1,er5=.4,body=.2,pivot_hi=.9,
        pivot_lo=.8,compression=1.2,activity=1.,depth_up=.4,depth_down=.2,reclaim=0.,rejection=0.,bos=0.,s1=0.,**{'s-1':0.}))
    f=pd.Series(dict(stage=2,side=1,age=2,distance=.2,er3=.5,correlation=.2))
    z=pd.Series(dict(early=False,side=1,previous='continue',phase='continue'))
    qt=SimpleNamespace(bid=100.,ask=100.01,time_msc=b+19000)
    with sqlite3.connect(':memory:') as c,patch('evolution26.alpha_advisory.closed_features',return_value=dict.fromkeys(CRYPTOS,r)),patch('evolution26.momentum_advisory.live_frame',return_value=dict.fromkeys(CRYPTOS,f)),patch('evolution26.early_impulse.market_frame',return_value=dict.fromkeys(CRYPTOS,z)),patch.object(a,'now',return_value=b+20000),patch.object(a.mt,'symbol_info_tick',return_value=qt):
        schema(c);alpha_schema(c)
        c.execute('create table early_episodes(symbol,bound,plan)')
        for sym in CRYPTOS:
            c.execute('insert into alpha_seals values(?,?,?,?,?,?,?,?)',('v',b,sym,1,b+1000,b+1001,b+1002,'{"momentum":{"forecast":{"net_r":0.1}}}'))
        a.cycle(c,b);a.cycle(c,b)
        row=c.execute('select seal,plan,arms from scenario_menus').fetchall()
        assert len(row)==1
        plan=json.loads(row[0][1])
        assert plan['picks']['F'] and any(v['family'] is None for v in plan['forecasts'].values())
        assert all('fill' not in arm for arm in json.loads(row[0][2]).values())

