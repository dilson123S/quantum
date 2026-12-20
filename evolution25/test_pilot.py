import ast
from decimal import Decimal
from types import SimpleNamespace

import pytest

from evolution import demo
from .pilot_build import render
from .sizing import lot_down, guardian
from .profit_settle import settle
from . import profit_settle


def pilot_packet(original=False):
    base, patched = render()
    changes = base if original else patched
    fn = next(n for n in ast.parse(changes["evolution/demo.py"]).body
              if isinstance(n, ast.FunctionDef) and n.name == "size_packet")
    ns = dict(vars(demo))
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "pilot_B/demo.py", "exec"), ns)
    return ns["size_packet"]


def test_pilot_uses_contract_minimum_without_inflating_budget():
    mt = SimpleNamespace(ORDER_TYPE_BUY=0, ORDER_TYPE_SELL=1,
        order_calc_profit=lambda _,symbol,v,entry,sl: (sl-entry)*100*v,
        order_calc_margin=lambda *a: 1.)
    snap = dict(symbol="XAUUSD",account=dict(margin_free=200),
        quote=dict(bid=101.,ask=101.1,receive_ms=99),contract=dict(volume_min=.01,volume_step=.01,
        volume_max=10.,trade_contract_size=100,point=.01,trade_tick_size=.01,trade_stops_level=1))
    fn=pilot_packet()
    packet=fn(mt,snap,"BUY",100.,103.,1.,1.2)
    assert packet["volume"]==.01 and packet["risk"]<=1.2
    with pytest.raises(ValueError,match="minimum_lot"):
        fn(mt,snap,"BUY",100.,103.,1.,1.)
    with pytest.raises(ValueError,match="minimum_lot"):
        pilot_packet(original=True)(mt,snap,"BUY",100.,103.,1.,1.2)
    snap["contract"].update(volume_min=.1,volume_step=.1)
    with pytest.raises(ValueError,match="minimum_lot"):
        fn(mt,snap,"BUY",100.,103.,1.,5.)


def test_downround_and_drawdown_guard():
    assert lot_down(19.99,100,.01,2,.01)==.19
    with pytest.raises(ValueError):
        guardian(939,1000,1000,0,0,0,.005,.015)


def test_empty_future_ticks_remain_unpriced(monkeypatch):
    import json
    import numpy as np
    row=dict(symbol="US Tech 100",entry_price=100.,stop=99.,target=102.,exit_ms=5300,
             deadline_ms=30000,features=json.dumps({"side":1}),entry_meta="{}",outcome='{"r":1}')
    monkeypatch.setattr(profit_settle.obs,"ticks",lambda *args:(np.array([]),)*3)
    assert settle(None,row,dict(context="{}",sealed_ms=5000))=={"coverage":"no_timely_executable_quote"}
