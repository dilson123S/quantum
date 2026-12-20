from types import SimpleNamespace as NS
from unittest.mock import Mock
from datetime import UTC,datetime

import execution.mt5_connector as transport
from execution.position_manager import PositionManager
from evolution23.gold_stop_watch import LOGIN,audit
from core.constants import DrawdownState

def test_terminal_journal_events():
    from evolution23.gold_stop_watch import journal_experts
    prefix="ID\t0\t18:55:57.885\tExperts\texpert XAUUSD_Bot_v3 (XAUUSD,H1) "
    lines=[prefix+"loaded successfully"]
    assert journal_experts(lines)=={("XAUUSD","H1"):"XAUUSD_Bot_v3"}
    lines.append(prefix+"removed")
    assert journal_experts(lines)=={("XAUUSD","H1"):None}
    lines.append("ID\t0\t00:00:00\tTerminal\tMetaTrader 5 x64 build 6380 started for MetaQuotes Ltd.")
    assert journal_experts(lines)=={}


def test_surface_only_alerts_on_transitions(monkeypatch):
    import sqlite3
    from evolution23 import gold_stop_watch as watch
    notify=Mock()
    monkeypatch.setattr(watch,"notify",notify)
    base=dict(charts={},permissions=[True,False,True,True],unknown=[])
    with sqlite3.connect(":memory:") as db:
        for stamp in range(0,600001,3000):
            watch.record_surface(db,base,stamp)
        assert db.execute("select count(*) from surface_history").fetchone()[0]==3
        notify.assert_not_called()
        attached=dict(base,charts={"1":{"expertmode":1,"expert_name":"fixture"}})
        for i,snapshot in enumerate([attached,attached,base,base]):
            watch.record_surface(db,snapshot,603000+i*3000)
        assert notify.call_count==2


def positions():
    return [NS(magic=n,ticket=n,identifier=n,symbol="XAUUSD",type=1,sl=4068.18)
            for n in (26082511,26082512,26082513,26082514,26082516)]


def test_real_connector_filters_before_manager_even_after_terminal_returns_every_magic(monkeypatch):
    broker=Mock()
    broker.positions_get.return_value=positions()
    monkeypatch.setattr(transport,"mt5",broker)
    connector=transport.MT5Connector()
    data=connector.get_positions(magic=26082514)
    manager=PositionManager(connector,Mock(),None)
    manager.check_stagnation_exit=Mock(return_value=False)
    manager.check_break_even=Mock()
    manager.check_partial_close=Mock()
    manager.manage_positions(data)
    assert [call.args[0].ticket for call in manager.check_break_even.call_args_list]==[26082514]


def test_reader_detects_each_historical_widening_and_uses_strongest_own_level():
    ps=positions()
    issues,_=audit(ps,{},lambda *_:4056.52)
    assert len(issues)==5
    p=ps[0]
    p.sl=4054
    issues,_=audit([p],{},lambda *_:4056.52)
    assert not issues
    key=repr((LOGIN,p.identifier,p.magic,p.symbol,-1))
    assert audit([p],{key:4052},lambda *_:4056.52)[0]
    p.type=0;p.sl=4040
    assert audit([p],{},lambda *_:4050)[0]
    p.sl=0
    assert audit([p],{},lambda *_:4050)[0]
    p.magic=26120371
    assert audit([p],{},lambda *_:4050)==({},[])


def test_drawdown_stops_gold_loop_before_position_management():
    from main import QuantTradingBot
    bot=Mock()
    bot.config.market.symbols=["XAUUSD"]
    bot._server_now.return_value=datetime(2026,11,4,15,57,tzinfo=UTC)
    bot.drawdown_tracker.update.return_value=DrawdownState.STOPPED
    QuantTradingBot.run(bot)
    bot.shutdown.assert_called_once()
    bot.connector.get_positions.assert_not_called()
    bot.pos_mgr.manage_positions.assert_not_called()
