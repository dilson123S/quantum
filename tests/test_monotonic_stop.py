import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import Mock

from execution import mt5_connector as connector
from execution.position_manager import PositionManager

class Stops(unittest.TestCase):
 def setUp(self):
    self.real=connector.mt5
    self.addCleanup(setattr,connector,'mt5',self.real)
    self.api=Mock(POSITION_TYPE_BUY=0,ACCOUNT_TRADE_MODE_DEMO=0,TRADE_ACTION_SLTP=6,TRADE_RETCODE_DONE=10009)
    connector.mt5=self.api
    self.api.account_info.return_value=S(trade_mode=0,server='Deriv-Demo',login=1)
    self.api.order_check.return_value=S(retcode=0)
    self.api.symbol_info.return_value=S(trade_tick_size=.05,digits=2,point=.01,trade_stops_level=5,trade_freeze_level=10)
    self.api.symbol_info_tick.return_value=S(bid=100,ask=100.05,time_msc=int(time.time()*1000))
    self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.c=connector.MT5Connector(protection_db=Path(self.tmp.name)/"guard.db");self.pos=S(ticket=11,magic=9,identifier=11,type=0,symbol='MOCK',sl=98,tp=103)
    self.c.get_position_by_ticket=lambda t:self.pos
    def send(req):
        self.pos.sl=req['sl']
        return S(retcode=10009)
    self.api.order_send.side_effect=send
 def mod(self,value,magic=9):return self.c.modify_position(11,sl=value,expected_magic=magic)
 def test_break_even_single_audit_record(self):
    import sqlite3
    from contextlib import closing
    self.pos.price_open=99.
    result=self.c.modify_position(11,sl=self.pos.price_open,expected_magic=9,caller="test.break_even")
    self.assertEqual(result.retcode,10009)
    self.api.order_send.assert_called_once()
    with closing(sqlite3.connect(self.c._audit_db)) as db:
        rows=db.execute("select ticket,caller,sl_before,sl_after,sl_observed_after,retcode_sent,state from modify_audit").fetchall()
    self.assertEqual(rows,[(11,"test.break_even",98,99,99,10009,"finished")])
 def test_modify_audit(self):
    import sqlite3
    from contextlib import closing
    self.mod(99)
    self.mod(98)
    self.api.order_send.side_effect=lambda req:S(retcode=10016,comment="broker refused")
    self.mod(99.5)
    with closing(sqlite3.connect(self.c._audit_db)) as db:
        rows=db.execute("select retcode,widening,sl_observed_after,caller from modify_audit order by rowid").fetchall()
        self.assertEqual([r[:3] for r in rows],[(10009,0,99),(10013,1,99),(10016,0,99)])
        self.assertTrue(all(r[3] for r in rows))
        db.execute("begin immediate")
        self.mod(98)
        self.assertTrue(list(Path(self.tmp.name).glob("stop_audit_*.log")))
    self.assertEqual(self.api.order_send.call_count,2)
 def test_both_sides_and_grid(self):
    for typ,old,new,worse in [(0,98,99.012,98.5),(1,102,101.012,101.5)]:
        self.pos.type=typ;self.pos.sl=old
        self.assertEqual(self.mod(new).retcode,10009)
        self.assertAlmostEqual(self.pos.sl,round(new))
        self.pos.sl=old
        self.assertNotEqual(self.mod(worse).retcode,10009)
 def test_refusals(self):
    for value,magic in [(99,None),(99,8),(0,9),(99.95,9),(float('nan'),9),(97,9)]:
        self.assertNotEqual(self.mod(value,magic).retcode,10009)
    self.api.order_send.assert_not_called()
 def test_restart(self):
    self.assertEqual(self.mod(99).retcode,10009);self.pos.sl=98
    self.c=connector.MT5Connector(protection_db=Path(self.tmp.name)/"guard.db");self.c.get_position_by_ticket=lambda t:self.pos
    self.assertNotEqual(self.mod(98.5).retcode,10009)
 def test_race(self):
    p=self.pos;changed=S(**vars(p));changed.sl=99.5
    self.c.get_position_by_ticket=Mock(side_effect=[p,changed])
    self.assertNotEqual(self.mod(99).retcode,10009);self.api.order_send.assert_not_called()
 def test_false_ack(self):
    self.api.order_send.side_effect=None;self.api.order_send.return_value=S(retcode=10009)
    self.assertNotEqual(self.mod(99).retcode,10009)
 def test_november_sell_cannot_be_widened_via_any_transport(self):
    self.pos.type=1
    self.pos.sl=4056.52
    self.api.symbol_info.return_value.trade_tick_size=.01
    for level in (4068.18,4068.72):
        self.assertEqual(self.mod(level).comment,"no_improvement")
    for send in (self.c.send_order,self.c.execute_with_retry):
        self.assertNotEqual(send({"action":6,"position":11,"sl":4068.18}).retcode,10009)
    self.api.order_send.assert_not_called()
 def test_postpartial(self):
    for typ in (0,1):
        for improved in (True,False):
            pos=S(ticket=11,identifier=11,magic=9,symbol='MOCK',type=typ,volume=2,price_open=100,price_current=103 if typ==0 else 97,sl=98 if typ==0 else 102,tp=105 if typ==0 else 95)
            current=S(**vars(pos))
            if improved:current.sl=101 if typ==0 else 99
            conn=Mock();conn.get_position_by_ticket.return_value=current
            conn.get_symbol_info.return_value=S(volume_min=.1,volume_step=.1,point=.01,digits=2)
            mgr=Mock();mgr.close_order.return_value=S(success=True);mgr.modify_sltp.return_value=S(success=True)
            pm=PositionManager(conn,mgr,S(trade=S(partial_close=True,partial_r=1,partial_percent=50)))
            self.assertTrue(pm.check_partial_close(pos))
            if improved:mgr.modify_sltp.assert_not_called()
            else:self.assertAlmostEqual(mgr.modify_sltp.call_args.kwargs['sl'],100.1 if typ==0 else 99.9)


