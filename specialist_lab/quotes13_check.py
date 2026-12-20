from types import SimpleNamespace
import unittest
from unittest.mock import patch
import numpy as np
from .quotes13 import acquire

class Quotes(unittest.TestCase):
    def test_future_direct_cannot_be_used_to_fill(self):
        tick=SimpleNamespace(time_msc=10005,bid=14.,ask=15.)
        rows=np.array([(9000,8.,9.),(9999,12.,13.),(10005,14.,15.)],
                      dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
        mt=SimpleNamespace(symbol_info_tick=lambda _:tick,copy_ticks_range=lambda *args:rows,COPY_TICKS_ALL=1)
        with patch("time.sleep"):
            q,_,meta=acquire(mt,"US Tech 100",lambda:10000,floor=9500,context=True)
            self.assertEqual((q.time_msc,meta["source"]),(9999,"incremental_context"))
            with self.assertRaisesRegex(ValueError,"future_quote"):
                acquire(mt,"US Tech 100",lambda:10000,context=False)
            with self.assertRaisesRegex(ValueError,"entry_window_elapsed"):
                acquire(mt,"US Tech 100",lambda:10000,deadline=9999)

if __name__=="__main__":unittest.main()
