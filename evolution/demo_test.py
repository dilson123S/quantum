"""Offline broker fault tests. The transport object in every test is an in-memory fake."""
from datetime import UTC, datetime
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from . import demo, demo_live as live


class FakeMT:
    ACCOUNT_TRADE_MODE_DEMO, ACCOUNT_MARGIN_MODE_RETAIL_HEDGING = 0,2
    ORDER_TYPE_BUY, ORDER_TYPE_SELL, POSITION_TYPE_SELL = 0,1,1
    DEAL_ENTRY_IN,DEAL_ENTRY_OUT,DEAL_ENTRY_OUT_BY = 0,1,3
    ORDER_FILLING_FOK,ORDER_FILLING_IOC,ORDER_TIME_GTC = 0,1,0
    TRADE_ACTION_DEAL,TRADE_ACTION_REMOVE = 1,8
    TRADE_RETCODE_DONE,TRADE_RETCODE_DONE_PARTIAL,TRADE_RETCODE_PLACED = 10009,10010,10008
    SYMBOL_TRADE_MODE_FULL = 4

    def __init__(self):
        self.positions, self.deals, self.orders, self.sent = [], [], [], []
        self.account = NS(login=123,server="Deriv-Demo",currency="USD",trade_mode=0,
                          trade_allowed=True,trade_expert=True,margin_mode=2,balance=10000,
                          equity=10000,margin_free=10000)
        self.tick = NS(bid=100,ask=101,time_msc=time.time_ns()//1000000-250)
        self.connected = True

    def symbol_info(self,symbol):
        return NS(visible=True,trade_mode=4,volume_min=.1,volume_max=10,volume_step=.1,trade_contract_size=100.,
                  trade_tick_size=.1,point=.1,trade_stops_level=1,filling_mode=1)

    def symbol_info_tick(self,symbol):
        return self.tick

    def positions_get(self,ticket=None):
        return tuple(p for p in self.positions if ticket is None or p.ticket==ticket)

    def orders_get(self,ticket=None):
        return ()

    def history_orders_get(self,start,end):
        return self.orders

    def history_deals_get(self,start,end):
        return self.deals

    def account_info(self):
        return self.account

    def terminal_info(self):
        return NS(connected=self.connected,trade_allowed=True,tradeapi_disabled=False)

    def order_calc_profit(self,action,symbol,volume,entry,sl):
        return -abs(sl-entry)*volume*10

    def order_calc_margin(self,action,symbol,volume,entry):
        return volume*10

    def order_check(self,request):
        return NS(retcode=0)

    def order_send(self,request):
        self.sent.append(request)
        num = len(self.sent)
        opening = "position" not in request
        if opening:
            self.positions.append(NS(symbol=request["symbol"],ticket=555,identifier=500,magic=demo.MAGIC,
                type=request["type"],volume=request["volume"],sl=request["sl"],tp=request["tp"],profit=0,swap=0))
        else:
            self.positions = [p for p in self.positions if p.ticket!=request["position"]]
        self.orders.append(NS(ticket=num, magic=demo.MAGIC,symbol=request["symbol"],comment=request["comment"]))
        self.deals.append(NS(position_id=500,symbol=request["symbol"],ticket=num+100,magic=demo.MAGIC,
            comment=request["comment"],entry=0 if opening else 1,volume=request["volume"],price=request["price"],
            time_msc=self.tick.time_msc,order=num,profit=0 if opening else 5,commission=-.2,swap=0,fee=0,reason=0))
        return NS(retcode=self.TRADE_RETCODE_DONE,order=num,deal=num+100)


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"state.db"
        self.db = live.open_live(self.path)
        self.addCleanup(lambda:self.db.close())
        self.mt = FakeMT()
        self.kw = dict(signal="one",symbol="XAUUSD",candidate="B1-NE",side="BUY",sl=99,tp=105,
                       cost_per_lot=2,bar_close_ms=self.mt.tick.time_msc-5000,
                       read_clock=lambda h:dict(lower_ms=-10,upper_ms=10))

    def arm_fixture(self):
        with self.db:
            self.db.execute("INSERT INTO authority VALUES (1,'123','B1-NE',?)",
                            (datetime.now(UTC).isoformat(),))

    def test_specialist_authority_risk_and_fresh_signal(self):
        self.check_specialist(live.PILOT,"US Tech 100",self.mt.tick.time_msc//1800000*1800000)

    def test_tokyo_session_risk_and_duplicate(self):
        self.check_specialist(live.TOKYO,"USDJPY",self.mt.tick.time_msc//86400000*86400000)
        with self.assertRaisesRegex(ValueError,"tokyo_signal_geometry_or_session"):
            live.submit_demo(self.db,self.mt,**dict(self.kw,candidate=live.TOKYO,symbol="USDJPY",pilot_distance=3,
                bar_close_ms=self.mt.tick.time_msc//86400000*86400000+12*3600000))

    def check_specialist(self,candidate,symbol,bar):
        self.arm_fixture()
        with self.db:
            self.db.execute("UPDATE authority SET candidate='evolution-b1-ne-v1'")
        kwargs=dict(self.kw,candidate=candidate,symbol=symbol,pilot_distance=3,bar_close_ms=bar)
        with self.assertRaisesRegex(ValueError,"candidate_not_authorized"):
            live.submit_demo(self.db,self.mt,**kwargs)
        with self.db:self.db.execute("INSERT INTO controls VALUES (?,'123')",(live.FLAGS[candidate],))
        at=kwargs["bar_close_ms"]+20000
        self.mt.tick.time_msc=at-250
        start=time.monotonic_ns()
        with patch("time.time_ns",side_effect=lambda:at*1000000+time.monotonic_ns()-start):
            live.submit_demo(self.db,self.mt,**kwargs)
            reports=live.reconcile_demo(self.db,self.mt)
            self.assertEqual(reports[0]["state"],"OPEN",reports[0]["diagnostics"])
            self.assertEqual(reports[0]["candidate"],candidate)
            self.assertLessEqual(reports[0]["packet"]["risk"],10.)
            with self.assertRaisesRegex(ValueError,"duplicate_signal"):
                live.submit_demo(self.db,self.mt,**kwargs)
            self.assertEqual(len(self.mt.sent),1)

    def test_unauthorized_and_wrong_account(self):
        with self.assertRaisesRegex(ValueError,"authorization"):
            live.submit_demo(self.db,self.mt,**self.kw)
        self.arm_fixture()
        self.mt.account.trade_mode=2
        with self.assertRaisesRegex(ValueError,"wrong_demo"):
            live.submit_demo(self.db,self.mt,**self.kw)
        self.assertFalse(self.mt.sent)

    def test_conflict_disconnection_clock(self):
        self.arm_fixture()
        self.mt.positions.append(NS(symbol="XAUUSD",magic=26082514,ticket=444))
        with self.assertRaisesRegex(ValueError,"foreign_same"):
            live.submit_demo(self.db,self.mt,**self.kw)
        self.mt.positions=[]
        self.mt.connected=False
        with self.assertRaisesRegex(ValueError,"disconnected"):
            live.submit_demo(self.db,self.mt,**self.kw)
        self.mt.connected=True
        self.mt.tick.time_msc+=10000
        with self.assertRaisesRegex(ValueError,"future_quote"):
            live.submit_demo(self.db,self.mt,**self.kw)
        self.assertFalse(self.mt.sent)

    def test_risk_limits_and_minimum_margin(self):
        self.assertEqual(demo.budget(10000,10000,10000,0),25)
        self.assertEqual(demo.budget(10000,10000,10000,0,2),18.75)
        for inputs in [(10000,10000,10000,75),(9850,10000,10000,0),(9400,9400,10000,0)]:
            with self.assertRaises(ValueError):
                demo.budget(*inputs)
        self.arm_fixture()
        self.mt.account.margin_free=.5
        with self.assertRaisesRegex(ValueError,"margin"):
            live.submit_demo(self.db,self.mt,**self.kw)
        self.mt.account.margin_free=10000
        self.kw["cost_per_lot"]=500
        with self.assertRaisesRegex(ValueError,"minimum_lot"):
            live.submit_demo(self.db,self.mt,**self.kw)
        self.kw.update(cost_per_lot=2,sl=102)
        with self.assertRaisesRegex(ValueError,"protection"):
            live.submit_demo(self.db,self.mt,**self.kw)
        self.assertFalse(self.mt.sent)

    def test_reconcile_after_restart_and_emergency(self):
        self.arm_fixture()
        out=live.submit_demo(self.db,self.mt,**self.kw)
        self.assertEqual(out["state"],"ACKNOWLEDGED")
        self.assertLessEqual(out["packet"]["risk"],25)
        self.db.close()
        self.db=live.open_live(self.path)
        self.assertEqual(live.reconcile_demo(self.db,self.mt)[0]["state"],"OPEN")
        with self.assertRaisesRegex(ValueError,"duplicate"):
            live.submit_demo(self.db,self.mt,**self.kw)
        self.mt.positions.append(NS(symbol="EURUSD",magic=26082514,ticket=444))
        report=live.service_demo(self.db,self.mt,emergency=True)[0]
        self.assertEqual(report["state"],"CLOSED")
        self.assertAlmostEqual(report["diagnostics"]["realized_net"],4.6)
        self.assertEqual(self.mt.positions[0].ticket,444)
        live.service_demo(self.db,self.mt,emergency=True)
        self.assertEqual(len(self.mt.sent),2)
        with self.assertRaisesRegex(ValueError,"latched"):
            live.submit_demo(self.db,self.mt,**(self.kw|{"signal":"two"}))

    def test_horizon_after_reconnect(self):
        self.arm_fixture()
        live.submit_demo(self.db,self.mt,**self.kw)
        self.mt.deals[0].time_msc-=7*86400000
        self.assertEqual(live.service_demo(self.db,self.mt)[0]["state"],"CLOSED")

    def test_account_and_tagged_loss_latches_survive_recovery(self):
        self.arm_fixture()
        live.submit_demo(self.db,self.mt,**self.kw)
        self.mt.positions[0].profit=-650
        self.mt.account.equity=12000  # Another strategy's gains cannot mask Evolution loss.
        live.reconcile_demo(self.db,self.mt)
        self.mt.positions[0].profit=0
        live.reconcile_demo(self.db,self.mt)
        with self.assertRaisesRegex(ValueError,"loss_limit_latched"):
            demo.check_loss_latches(self.db,datetime.now(UTC).date().isoformat())
        self.assertTrue(self.db.execute("SELECT 1 FROM controls WHERE key='drawdown'").fetchone())

    def test_aligned_lots_with_contract_floor(self):
        self.mt.symbol_info=lambda _: NS(visible=True,trade_mode=4,volume_min=.01,volume_max=10,volume_step=.01,trade_contract_size=100.,
            trade_tick_size=.1,point=.1,trade_stops_level=1,filling_mode=1)
        self.arm_fixture()
        self.kw["cost_per_lot"]=3000
        with self.assertRaisesRegex(ValueError,"minimum_lot_exceeds_budget"):
            live.submit_demo(self.db,self.mt,**self.kw)
        self.kw.update(cost_per_lot=2,sl=99.03)
        with self.assertRaisesRegex(ValueError,"price_grid"):
            live.submit_demo(self.db,self.mt,**self.kw)

        self.kw.update(cost_per_lot=1300,sl=99)
        live.submit_demo(self.db,self.mt,**self.kw)
        self.assertEqual(self.mt.sent[-1]["volume"],.01)

    def test_timeout_unknown_never_retries(self):
        self.arm_fixture()
        with patch.object(self.mt,"order_send",return_value=None) as send:
            out=live.submit_demo(self.db,self.mt,**self.kw)
            self.assertEqual(out["state"],"UNKNOWN")
            with self.assertRaisesRegex(ValueError,"outstanding"):
                live.submit_demo(self.db,self.mt,**(self.kw|{"signal":"two"}))
            self.assertEqual(send.call_count,1)

    def test_account_switch_during_broker_check(self):
        self.arm_fixture()
        def switch(request):
            self.mt.account.trade_mode=2
            return NS(retcode=0)
        with patch.object(self.mt,"order_check",side_effect=switch):
            out=live.submit_demo(self.db,self.mt,**self.kw)
        self.assertEqual(out["state"],"REJECTED")
        self.assertIn("wrong_demo_account",out["rejection"])
        self.assertFalse(self.mt.sent)

    def test_margin_shrinks_after_precheck(self):
        self.arm_fixture()
        def shrink(request):
            self.mt.account.margin_free=.01
            return NS(retcode=0)
        with patch.object(self.mt,"order_check",side_effect=shrink):
            result=live.submit_demo(self.db,self.mt,**self.kw)
        self.assertEqual(result["state"],"REJECTED")
        self.assertIn("final_margin",result["rejection"])
        self.assertFalse(self.mt.sent)

    def test_clock_jumps_between_precheck_and_transport(self):
        self.arm_fixture()
        original=time.monotonic_ns
        adjusted=[0]
        def jump(request):
            adjusted[0]=6000000000
            return NS(retcode=0)
        with patch.object(self.mt,"order_check",side_effect=jump), patch.object(time,"monotonic_ns",side_effect=lambda:original()+adjusted[0]):
            result=live.submit_demo(self.db,self.mt,**self.kw)
        self.assertEqual(result["rejection"],"market_or_clock_changed")
        self.assertFalse(self.mt.sent)

    def test_unknown_inventory_does_not_strand_known_stop(self):
        self.arm_fixture()
        live.submit_demo(self.db,self.mt,**self.kw)
        self.mt.positions[0].sl=0
        self.mt.positions.append(NS(identifier=333,ticket=333,symbol="EURUSD",magic=demo.MAGIC))
        with self.assertRaisesRegex(ValueError,"unmatched_evolution"):
            live.service_demo(self.db,self.mt)
        self.assertEqual([p.ticket for p in self.mt.positions],[333])
        self.assertEqual(self.mt.sent[-1]["position"],555)

    def test_close_recovers_pretransport_quote_failure(self):
        self.arm_fixture()
        live.submit_demo(self.db,self.mt,**self.kw)
        self.mt.positions[0].tp=0
        with patch.object(self.mt,"symbol_info_tick",return_value=None), self.assertRaisesRegex(ValueError,"close_quote"):
            live.service_demo(self.db,self.mt)
        self.assertEqual(live.service_demo(self.db,self.mt)[0]["state"],"CLOSED")

    def test_concurrent_workers_share_one_submission(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        self.arm_fixture()
        barrier=Barrier(2)
        def worker():
            from contextlib import closing
            with closing(live.open_live(self.path)) as db:
                barrier.wait(timeout=5)
                try:
                    return live.submit_demo(db,self.mt,**self.kw)["state"]
                except ValueError as exc:
                    return str(exc)
        with ThreadPoolExecutor(2) as pool:
            jobs=[pool.submit(worker) for _ in range(2)]
            self.assertEqual(sorted(j.result() for j in jobs),["ACKNOWLEDGED","duplicate_signal"])
        self.assertEqual(len(self.mt.sent),1)

    def test_two_closed_losses_reduce_next_risk(self):
        self.arm_fixture()
        for i in range(2):
            # Broker fixture uses distinct position IDs for each completed trade.
            self.mt.tick.time_msc=time.time_ns()//1000000-150
            opened=live.submit_demo(self.db,self.mt,**(self.kw|{"signal":str(i)}))
            identifier=500+i
            self.mt.deals[-1].position_id=identifier
            self.mt.positions[0].identifier=identifier
            self.assertGreater(opened["packet"]["risk"],18.75)
            with self.assertRaisesRegex(ValueError,"close_reason_required"):
                live.close_demo(self.db,self.mt,str(i)," ")
            live.close_demo(self.db,self.mt,str(i),"fixture_exit")
            self.mt.deals[-1].position_id=identifier
            self.mt.deals[-1].profit=-3
        final=live.submit_demo(self.db,self.mt,**(self.kw|{"signal":"third"}))
        self.assertLessEqual(final["packet"]["risk"],18.75)


if __name__=="__main__":
    unittest.main()
