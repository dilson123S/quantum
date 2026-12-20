from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from evolution import pilot13,demo_live,memory
from . import observer

class Bridge(unittest.TestCase):
    def test_sealed_signal_idempotent_across_polls(self):
        at=1800000*1000
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            with closing(observer.connect(root/"source.db")) as src,closing(memory.connect(root/"memory.db")) as mem,closing(demo_live.open_live(root/"ledger.db")) as ledger:
                src.execute("INSERT INTO opportunities VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",("source","hypothetical","US Tech 100","mean_reversion",30,at,at+3,'{"hold_bars":8,"target_r":1.5,"side":1,"stop_distance":6}','{"recommendation":"REJECT"}',observer.encode(dict(quote_ms=at+1,expected_cost_unit=2)),"ACCEPT","REJECT_CONTEXT"))
                src.commit()
                ledger.execute("INSERT INTO authority VALUES(1,'123','evolution-b1-ne-v1','2026-01-01')")
                ledger.execute("INSERT INTO controls VALUES('nasdaq_m30_demo','123')")
                with patch.object(pilot13,"SOURCE",root/"source.db"),patch.object(pilot13,"now_ms",return_value=at+10),patch.object(pilot13,"submit_demo",return_value=dict(state="ACKNOWLEDGED")) as send:
                    self.assertEqual(pilot13.poll(mem,ledger,None,None),"ACKNOWLEDGED")
                    self.assertEqual(pilot13.poll(mem,ledger,None,None),"already_recorded")
                    send.assert_called_once()
                    self.assertEqual(tuple(mem.execute("SELECT strategy,origin,decision FROM opportunities").fetchone()),("mean_reversion/M30","demo","pending"))

if __name__=="__main__":unittest.main()
