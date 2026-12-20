"""Causality, baseline parity, risk accounting and persistent shadow checks."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import numpy as np
import pandas as pd
from .rules import OUT,signals,session
from .portfolio import BOUNDS
from .proposal import ARM,proposal
from strategy_lab.market import CACHE
from specialist_lab.observer import connect,now

class Integrity(unittest.TestCase):
    def test_prefix_equal(self):
        b=pd.read_pickle(CACHE/"US Tech 100_15.pkl").iloc[:3000]
        peer=pd.read_pickle(CACHE/"US SP 500_15.pkl")
        full=signals(b,peer,"relative_strength/M15/US Tech 100")
        cut=b.index[1900]
        pd.testing.assert_frame_equal(signals(b.loc[:cut],peer.loc[:cut],"relative_strength/M15/US Tech 100"),full.loc[:cut])
        self.assertGreater(len(full.loc[:cut]),0)
    def test_session_and_retroactive_signal(self):
        ts=pd.Timestamp("2026-11-24T01:00:00Z");stamp=int(ts.timestamp()*1000)
        self.assertEqual(session([ts])[0],"Tokyo")
        f=dict(arm=ARM,symbol="USDJPY",side=1,stop_distance=.07,accepted=True)
        self.assertEqual(proposal(f,stamp,stamp+1),proposal(f,stamp,stamp+2))
        with self.assertRaises(ValueError):proposal(f,stamp,stamp+180000)
    def test_live_shadow_isolated(self):
        with TemporaryDirectory() as tmp:
            db=connect(Path(tmp)/"paper.db")
            db.execute("insert into opportunities values(?,?,?,?,?,?,?,?,?,?,?,?)",("stable","hypothetical","USDJPY","test",15,1,2,"{}","{}","{}","True","WAIT"))
            with self.assertRaises(Exception):db.execute("update opportunities set decision='ACCEPT'")
            db.close()
    def test_period_accounting(self):
        close=pd.read_pickle(OUT/"closes.pkl")
        df=pd.read_json(OUT/"books_1.json")
        for r in df.itertuples():
            sub=close[(close.capital==r.capital)&(close.book==r.book)]
            self.assertEqual(len(sub),r.n);self.assertAlmostEqual(sub.net.sum(),r.net_usd,places=5)
            self.assertFalse(sub.duplicated(["arm","symbol","signal_ms"]).any())
            self.assertTrue((sub.signal_ms<=sub.fill_ms).all() and (sub.fill_ms<=sub.exit_ms).all())
            self.assertTrue((sub.reserved>0).all())
    def test_sample_cutoff(self):
        p=json.loads((OUT/"prior.json").read_text())
        self.assertLess(p["last_exit"],BOUNDS[-1])
        self.assertLess(BOUNDS[-1],now())

if __name__=="__main__":unittest.main()
