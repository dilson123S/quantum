import json
import sqlite3
import numpy as np
import pandas as pd
from .entry_direction import HORIZONS, feature_frames, path_labels, pressure, structure
from .direction_models import masks, transform
from .direction_validation import setup as setup_schema, seal, settle, M
from .direction_portfolio import triggers, evaluate


def sample(n):
    rng=np.random.default_rng(10);p=100+rng.normal(size=n).cumsum()
    return pd.DataFrame(dict(open=p-.1,close=p,high=p+.3,low=p-.3,spread=1,tick_volume=5),
                        index=pd.date_range('2026-01-01',periods=n,freq='5min',tz='UTC'))


def test_pivots_and_features_cannot_observe_future():
    data=sample(550);one=feature_frames({'BTCUSD':data.iloc[:505]})['BTCUSD']
    altered=data.copy();altered.iloc[505:,altered.columns.get_loc('close')]+=10
    two=feature_frames({'BTCUSD':altered})['BTCUSD']
    pd.testing.assert_frame_equal(one,two.loc[one.index])
    high=data.iloc[:30].copy();high.iloc[20,high.columns.get_loc('high')]=1000
    s=structure(high)
    assert abs(s.pivot_hi.iloc[21])<100 and s.pivot_hi.iloc[22]>10


def test_label_uses_executable_spread_and_rejects_gaps():
    t=np.arange(0,121000,1000);p=np.linspace(100,102,len(t))
    y=path_labels((t,p-.2,p+.2),0,1,2,.001)
    assert y['direction']==1 and y['long_net']<y['return_mid'] and y['barrier_0.25']==1
    assert path_labels((t[[0,-1]],p[[0,-1]],p[[0,-1]]),0,2,2,.001) is None
    assert path_labels((t,p-2,p+2),0,1,2,.001)['direction']==0
    np.testing.assert_equal(pressure((t,p,p+.02),60000),pressure((t[:60],p[:60],p[:60]+.02),60000))


def test_embargo_and_temperature():
    days=pd.date_range('2026-01-01',periods=5000,freq='5min',tz='UTC')
    d=pd.DataFrame({'bound':days.as_unit('ms').asi8})
    groups=masks(d,['2026-01-04','2026-01-07','2026-01-10','2026-01-13'])
    for a,b in zip(groups,groups[1:]):assert d.bound[b].min()-d.bound[a].max()>123*M
    p=transform(np.array([[.01,.1,.89]]),1.5)
    assert np.isclose(p.sum(),1) and p.argmax()==2


def test_seal_restart_and_maturity(tmp_path):
    path=tmp_path/'test.sqlite3';b=900000;inp={'atr':1.,'point':.01}
    forecasts={h:{'p_up':.4} for h in HORIZONS}
    c=sqlite3.connect(path);setup_schema(c)
    assert not seal(c,'v','SOLUSD',b,b+3*M,inp,forecasts)
    assert seal(c,'v','SOLUSD',b,b+20,inp,forecasts);c.commit();c.close()
    c=sqlite3.connect(path);setup_schema(c)
    seal(c,'v','SOLUSD',b,b+30,inp,{h:{'p_up':.8} for h in HORIZONS})
    def tape(s,a,z):
        t=np.arange(a,z+1000,1000);p=np.full(len(t),40.)
        return t,p,p+.01
    settle(c,'v',b+5*M,tape);settle(c,'v',b+5*M,tape)
    assert c.execute("select count(*) from directional_forecasts where state='mature'").fetchone()==(1,)
    row=c.execute("select forecast,result,seal from directional_forecasts where h=1").fetchone()
    assert json.loads(row[0])['p_up']==.4 and json.loads(row[1])['direction']==0 and row[2]==b+20


def test_flat_is_not_an_independent_opposite_signal_or_a_win():
    r=dict(state=1,rejection=0,v1=-1,v3=-.5,v12=1,a3=-1)
    assert triggers(r)==(0,0)
    m=evaluate([],[],[0,86400000])
    assert m['trades']==m['wins']==m['converted']==0 and m['pf'] is None


def test_prospective_books_keep_unknown_distinct_and_value_eligible_legs(monkeypatch):
    from types import SimpleNamespace
    from . import direction_validation as v
    c=sqlite3.connect(':memory:');setup_schema(c)
    c.execute('create table strategic_entry_blocks(bound integer,plan text,seal integer)')
    bound=120*M
    clock=[bound+5000];monkeypatch.setattr(v,'now',lambda:clock[0])
    spec=dict(volume_min=.01,volume_step=.01,volume_max=10,trade_tick_size=.01,point=.01,trade_stops_level=1,trade_contract_size=1.)
    monkeypatch.setattr(v.mt,'symbol_info',lambda s:SimpleNamespace(**spec))
    for symbol in v.CRYPTOS:
        f={h:{} for h in HORIZONS}
        f[30]=dict(technical_reference='unknown',candidates=[])
        if symbol=='SOLUSD':
            f[30]['candidates'].append(dict(arm='SOLUSD/pb_dynamics/M5',side=1,dist=2.,
                expected_net_r=.2,direction_ev=.1,direction_leads=True,margin_ratio=.05))
        seal(c,'test',symbol,bound,clock[0],{'atr':1,'point':.01},f)
    v.choices(c,'test',bound)
    clock[0]=bound+124*M
    def tape(s,a,z):
        t=np.arange(a,z+1,1000);p=np.linspace(100,109,len(t))
        return t,p,p+.1
    monkeypatch.setattr(v,'fetch',tape)
    v.choices(c,'test',bound);v.choices(c,'test',bound)
    rows=c.execute('select result from directional_choices').fetchall()
    assert len(rows)==1
    r=json.loads(rows[0][0])
    assert r['E']['net_usd']>0 and r['E']['reason']=='TP'
    assert r['A']['net_usd'] is None and r['C_existing']['state']=='unknown'


def test_review_groups_contemporaneous_assets_and_preserves_60_30_threshold():
    from evolution23.periodic import review_direction_windows
    c=sqlite3.connect(':memory:');setup_schema(c)
    for i in range(90):
        b=(i+1)*120*M
        for sym in ('SOLUSD','XRPUSD'):
            f={h:{'p_down':.3,'p_neutral':.2,'p_up':.5} for h in HORIZONS}
            seal(c,'v',sym,b,b+20,{},f)
        c.execute("update directional_forecasts set state='mature',available=?,result=? where bound=? and h=5",
                  (b+9*M,json.dumps({'direction':[-1,0,1][i%3]}),b))
        if i in (58,59,88,89):
            review_direction_windows(c,b+10*M)
            counts=[r[0] for r in c.execute('select n from directional_reviews order by n')]
            assert counts==([] if i==58 else [60,90] if i==89 else [60])


