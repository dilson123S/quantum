"""End-to-end synthetic clock/quote check; real model and cost gate, disposable SQLite."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from . import observer as o


class Lifecycle(unittest.TestCase):
    def test_seal_before_fill_maturity_and_crash_recovery(self):
        signal=o.now()//o.WIDTH*o.WIDTH
        times=pd.date_range(end=pd.Timestamp(signal,unit="ms",tz="UTC"),periods=128,freq="15min")
        bars=pd.DataFrame({"spread":.18},index=times)
        features=dict(symbol="XAUUSD",strategy="momentum",minutes=15,regime="up/normal/normal",
            regime_transition=False,side=1,quality=.8,h1_direction=1,h4_direction=1,
            accepted=False,reason="fixture veto",stop_distance=2.,target_r=1.5,hold_bars=16)
        tick=NS(bid=3000.,ask=3000.18,time_msc=signal+500)
        mt=NS(symbol_info_tick=lambda s:tick,COPY_TICKS_ALL=1)
        clock=[signal+1000]
        with tempfile.TemporaryDirectory() as tmp,patch.object(o,"now",side_effect=lambda:clock[0]):
            db_path=Path(tmp)/"memory.sqlite3"
            with closing(o.connect(db_path)) as db:
                o.decision(mt,db,"XAUUSD",15,signal,bars,features)
                row=db.execute("SELECT * FROM opportunities JOIN paths USING(id)").fetchone()
                self.assertEqual(row["decision"],"REJECT_TECHNICAL")
                self.assertTrue(json.loads(row["prediction"])["model_version"])
                with self.assertRaises(sqlite3.IntegrityError),db:
                    db.execute("UPDATE opportunities SET decision='ACCEPT'")
                o.fill(mt,db,row)
                self.assertIsNone(db.execute("SELECT entry_ms FROM paths").fetchone()[0])
            with closing(o.connect(db_path)) as db:
                select="SELECT * FROM opportunities JOIN paths USING(id)"
                row=db.execute(select).fetchone()
                clock[0]+=3000;tick.time_msc=clock[0]-200
                o.fill(mt,db,row)
                row=db.execute(select).fetchone()
                self.assertLess(row["sealed_ms"],row["entry_ms"])
                clock[0]+=6000
                mt.copy_ticks_range=lambda *args:None
                with self.assertRaises(ValueError):
                    o.mature(mt,db,row)
                self.assertEqual(db.execute(select).fetchone()["last_ms"],row["last_ms"])
                tape=np.array([(row["entry_ms"]+1,3001.,3001.18),(row["entry_ms"]+15,3004.,3004.18),
                               (row["entry_ms"]+15,2996.,2996.18)],
                              dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
                mt.copy_ticks_range=lambda *args:tape
                o.mature(mt,db,row)
                result=db.execute(select).fetchone()
                self.assertEqual(result["origin"],"hypothetical")
                self.assertEqual(result["state"],"MATURE")
                out=json.loads(result["outcome"])
                self.assertAlmostEqual(out["net"],out["gross"]-out["spread"]-out["slip"]-out["fee"]+out["swap"])
                self.assertGreater(out["r"],0)
                self.assertEqual(out["exit_reason"],"TP")


if __name__=="__main__":unittest.main()
