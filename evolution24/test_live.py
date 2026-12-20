import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from . import feedback, live
from .memory import NASDAQ, TOKYO, arm_name, category, identity, recovery_links
from . import settlement
import numpy as np


class ExperienceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.db=live.initialize(Path(self.temp.name)/"test.sqlite3")

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_same_bar_is_one_frozen_prediction(self):
        t=1800000000000
        f=dict(strategy="mean_reversion",side=1,quality=.5,regime="range",stop_distance=1,hold_bars=8,target_r=1.5)
        src=dict(id="source1",signal_ms=t,sealed_ms=t+10,minutes=30,strategy="mean_reversion",
                 symbol="US Tech 100",decision="REJECT_COST",technical="ACCEPT")
        inputs=[(f,{},src,"specialists13"),(f,{},dict(src,id="source2"),"evolution20")]
        with patch.object(live,"fresh_candidates",return_value=inputs),patch.object(live.obs,"now",return_value=t+20),patch.object(live,"enrich"):
            for _ in range(2):
                live.capture(self.db,lambda ctx,k:dict(action="IMMEDIATE",version="test",eligible=True))
        row=self.db.execute("SELECT * FROM opportunities").fetchone()
        self.assertEqual(row["decision"],"REJECT_COST")
        self.assertEqual(json.loads(row["prediction"])["effective_action"],"OBSERVE")
        self.assertEqual(self.db.execute("SELECT count(*) FROM source_refs").fetchone()[0],2)
        with self.assertRaises(Exception):self.db.execute("UPDATE opportunities SET decision='ACCEPT'")
        self.assertEqual(self.db.execute("SELECT count(*) FROM opportunities").fetchone()[0],1)

    def test_diagnostics_and_aliases(self):
        self.assertEqual(arm_name({},"mean_reversion/M30","US Tech 100",30),NASDAQ)
        self.assertEqual(arm_name({},"volatility_expansion/M15/Tokyo","USDJPY",15),TOKYO)
        self.assertEqual(category("missed_window",0),"ventana_sin_señal_verificable")
        self.assertEqual(category("no_trigger",0),"sin_señal")
        self.assertNotEqual(identity("a","s",23,1),identity("a","s",23,-1))

    def test_temporal_feedback(self):
        for i in range(60):
            t=10000*i+1000
            c=dict(quality=.5,side=1,h1_direction=1,h4_direction=-1)
            key=str(i)
            self.db.execute("INSERT INTO opportunities VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (key,"hypothetical","US Tech 100",NASDAQ,30,t,t+2,json.dumps(c),'{"eligible":true}',"{}","ACCEPT","WAIT"))
            self.db.execute("INSERT INTO paths(id,state,entry_ms,exit_ms,outcome) VALUES(?,?,?,?,?)",
                (key,"MATURE",t+4,t+50,json.dumps(dict(r=1 if i%2 else -1))))
            ctx=dict(progress_r=.5,trough_r=-.1,elapsed_minutes=10,spread_stop=.01,available_net_r=.4)
            self.db.execute("INSERT INTO exit_predictions VALUES(?,?,?,?,?,?)",
                (key,.5,t+20,t+18,json.dumps(ctx),'{"eligible":true}'))
        self.db.commit()
        self.assertEqual(feedback.review(self.db,591010)["trained"],0)
        a=feedback.review(self.db,700000);self.assertEqual(a["trained"],2)
        self.assertEqual(feedback.review(self.db,700001)["trained"],2)
        self.assertIsNone(feedback.advise(self.db,NASDAQ,dict(c,signal_ms=1)))
        self.assertIsNotNone(feedback.advise(self.db,NASDAQ,dict(c,signal_ms=700002)))
        self.assertIsNotNone(feedback.exit_advice(self.db,dict(ctx,decision_ms=700002)))

    def test_recovery_requires_later_distinct_signal(self):
        a=dict(id="a",reason="lote_mínimo",origin="demo_decision",action="rejected",signal_ms=1000,
               arm="B1-NE/60",symbol="USDJPY",context={"side":1})
        b=dict(a,id="b",origin="prospective_hypothetical",action="ACCEPT",reason="ACCEPT")
        self.assertEqual(recovery_links([a,b]),[])
        self.assertEqual(recovery_links([a,dict(b,signal_ms=2000)])[0]["subsequent_id"],"b")

    def test_exit_alternatives_use_quotes_after_sealing(self):
        clock=np.array([1000,1050,1100,1150,1200])
        bid=np.array([100.,105.,104.,103.,102.]);ask=bid+.2
        meta=dict(source_ms=1000,fill_ms=1000,entry_price=100.2,side=1,volume=1.,
                  risk=10.,mid=100.1,spread=.2,fee=.05)
        outcome=dict(r=.17,net=1.7,gross=2.,spread=.2,slip=.05,fee=.05,swap=0.,
                     exit_ms=1200,exit_price=102.,exit_reason="TIME")
        r=dict(id="x",features='{"side":1}',entry_meta=json.dumps(meta),outcome=json.dumps(outcome),
               prediction='{"action":"IMMEDIATE"}',decision="ACCEPT",strategy=NASDAQ,symbol="US Tech 100",
               entry_ms=1000,exit_ms=1200,stop=90.2,entry_price=100.2)
        self.db.execute("INSERT INTO exit_predictions VALUES(?,?,?,?,?,?)",
                        ("x",.25,1100,1050,"{}",'{"action":"CLOSE","eligible":true}'))
        with patch.object(settlement.obs,"ticks",return_value=(clock,bid,ask)),patch.object(settlement,"context_triggers",return_value={}):
            evidence=settlement.review_path(None,self.db,r)
        cp=evidence["checkpoints"][0]
        self.assertEqual(cp["first_executable_ms"],1150)
        self.assertAlmostEqual(cp["net_r_by_action"]["HOLD"],.17)
        self.assertNotIn("CLOSE_PARTIAL",cp["net_r_by_action"])
