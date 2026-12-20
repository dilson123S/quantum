"""Isolated read-only audit integration checks with a fake broker and temporary journals."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest

from evolution23.fill_audit import MAGIC, run


class Broker:
    ACCOUNT_TRADE_MODE_DEMO = DEAL_ENTRY_IN = DEAL_TYPE_BUY = 0
    DEAL_ENTRY_OUT = DEAL_TYPE_SELL = 1
    DEAL_ENTRY_OUT_BY = 3

    def __init__(self):
        self.login = 7
        self.closed = False
        self.calls = 0

    def account_info(self):
        self.calls += 1
        return NS(login=self.login,server="Deriv-Demo",currency="USD",trade_mode=0)

    def history_deals_get(self,*args,position=None):
        data = dict(magic=MAGIC,symbol="EURUSD",position_id=44,comment="qe",volume=.1,reason=3)
        entry = NS(**data,ticket=21,order=11,entry=0,type=0,time_msc=200000,price=1.25,
                   profit=0.,commission=-.2,fee=-.01,swap=0.)
        exit_ = NS(**data,ticket=22,order=12,entry=1,type=1,time_msc=300000,price=1.3,
                   profit=10.,commission=-.2,fee=-.02,swap=-.75)
        return [entry, exit_] if self.closed and position else [entry]

    def history_orders_get(self,*,ticket):
        return [NS(ticket=ticket,sl=1.2,tp=1.35)]


class FillAuditTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.live = self.root/"evolution/runtime/demo-live.sqlite3"
        self.mem = self.root/"evolution/results/memory.sqlite3"
        self.index = self.root/"evolution23/results/experience.sqlite3"
        self.broker = Broker()
        for path,sql in [
            (self.live,"""create table authority(id,login); insert into authority values(1,'7');
                create table intents(signal,token,candidate,symbol,state,packet,attempted_ms,order_ticket,deal_ticket,report);"""),
            (self.mem,"""create table opportunities(id,origin,strategy,decision_ms,features,ticket);
                create table outcomes(id,details,diagnostic);"""),
            (self.index,"create table experiences(source,id,origin,state,seal_hash,outcome,diagnosis);")]:
            path.parent.mkdir(parents=True,exist_ok=True)
            with closing(sqlite3.connect(path)) as db:
                db.executescript(sql)

    def execute(self,path,sql,values):
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(sql,values)

    def stage(self,closed,net=8.82):
        self.broker.closed = closed
        state = "CLOSED" if closed else "OPEN"
        packet = dict(candidate="b1",symbol="EURUSD",magic=MAGIC,source="demo",volume=.1,side="BUY",
                      risk=12.,requested_price=1.24,stop_loss=1.2,take_profit=1.35)
        d = dict(executed_price=1.25,realized_net=net if closed else None)
        report = dict(state=state,volume=.1,entry_deals=[21],exit_deals=[22] if closed else [],diagnostics=d,
                      entry_time_ms=200000,exit_time_ms=300000 if closed else None,exit_price=1.3 if closed else None)
        self.execute(self.live,"insert into intents values(?,?,?,?,?,?,?,?,?,?)",
                     ("s","qe","b1","EURUSD",state,json.dumps(packet),190000,11,21,json.dumps(report)))
        self.execute(self.mem,"insert into opportunities values(?,?,?,?,?,?)",
                     ("s","demo","test",190000,'{"regime":"neutral"}',json.dumps(dict(broker=report))))
        if closed:
            self.execute(self.mem,"insert into outcomes values(?,?,?)",("s",json.dumps(dict(net=net)), '{"labels":["GOOD_WIN"]}'))
        self.execute(self.index,"insert into experiences values(?,?,?,?,?,?,?)",
                     ("evolution","s","mt5_demo_fill",state,"hash",json.dumps(dict(net=net,broker_report=report)),"{}"))

    def audit(self):
        return run(self.root,self.broker)

    def test_empty_does_not_contact_broker(self):
        self.assertEqual(self.audit()["status"],"ESPERANDO")
        self.assertEqual(self.broker.calls,0)

    def test_open(self):
        self.stage(False)
        result = self.audit()
        self.assertEqual(result["status"],"SEGUIMIENTO",result["alerts"])
        self.assertEqual(result["open_signals"],["s"])
        self.assertTrue(result["first_entry"]["broker"]["protections"][0]["matches"])

    def test_closed_reconciled_and_idempotent(self):
        self.stage(True)
        db_bytes = {p:p.read_bytes() for p in (self.live,self.mem,self.index)}
        first = self.audit()
        self.assertEqual(first["status"],"CERRADO",first["alerts"])
        pnl = first["closures"][0]["pnl_usd"]
        self.assertEqual(pnl["gross"],10.)
        self.assertAlmostEqual(pnl["net"],8.82)
        saved = self.root/"evolution23/results/fill_audit.json"
        mtime = saved.stat().st_mtime_ns
        self.assertEqual(self.audit(),first)
        self.assertEqual(saved.stat().st_mtime_ns,mtime)
        self.assertEqual(len(list(saved.parent.glob("fill_audits/close_*.json"))),1)
        self.assertEqual(db_bytes,{p:p.read_bytes() for p in db_bytes})

    def test_wrong_account_and_delayed_memory(self):
        self.stage(True)
        self.broker.login = 8
        self.execute(self.index,"delete from experiences",())
        result = self.audit()
        self.assertEqual(result["status"],"REVISAR")
        self.assertIsNone(result["closures"][0]["pnl_usd"])
        self.assertTrue(any("pin" in a for a in result["alerts"]))
        self.assertTrue(any("memoria" in a for a in result["alerts"]))

    def test_net_mismatch(self):
        self.stage(True,net=9.)
        result = self.audit()
        self.assertEqual(result["status"],"REVISAR")
        self.assertFalse(result["closures"][0]["pnl_usd"]["reconciled"])


if __name__ == "__main__":
    unittest.main()
