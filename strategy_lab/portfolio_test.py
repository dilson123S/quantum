"""Regression checks for chronological strategy selection and shared exposure controls."""
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch

import numpy as np
import pandas as pd

from . import portfolio as p


class PortfolioTests(TestCase):
    def test_selection_cannot_use_later_outcomes_or_references(self):
        rows=[]
        for k in range(24):
            for cost in (1.,1.5):
                for arm in ("valid/15","baseline_reference/30"):
                    rows.append(dict(arm=arm,signal_ms=k,exit_ms=k+1,cost=cost,fold=k//12,r=.3,net=3.))
        # Huge future payouts on signals already issued must not win a seat.
        rows.extend(dict(arm="late/15",signal_ms=k,exit_ms=1000,cost=1.5,fold=0,r=100.,net=1000.)
                    for k in range(30))
        selection=p.train_selection(pd.DataFrame(rows),100)
        self.assertEqual(selection["selected"],[p.FROZEN,"valid/15"])
        self.assertNotIn("late/15",selection["evidence"])

    def test_conflicts_duplicates_minimum_and_global_caps(self):
        b=p.Allocation(0,p.DAY,1.)
        quote=(np.array([1]),np.array([100.]),np.array([100.]))
        def intent(symbol,arm,side=1,unit=10):
            return SimpleNamespace(arm=arm,symbol=symbol,signal_ms=1,fill_ms=1,
                side=side,entry_price=100.,unit_risk=unit,fee=0.)
        with patch.object(p.frozen,"market_day",return_value=quote):
            a=intent("US SP 500","a")
            self.assertEqual(b.consider(a),"accepted")
            self.assertEqual(b.consider(a),"duplicate_signal")
            self.assertEqual(b.consider(intent("US SP 500","b")),"same_symbol_duplicate_exposure")
            self.assertEqual(b.consider(intent("US SP 500","c",-1)),"opposite_signal")
            self.assertEqual(b.consider(intent("US Tech 100","d")),"accepted")
            self.assertEqual(b.consider(intent("Wall Street 30","e")),"correlated_exposure_cap")
            self.assertEqual(b.consider(intent("EURUSD","f",unit=1e7)),"minimum_lot_or_global_headroom")
            self.assertEqual(b.consider(intent("GBPUSD","g")),"accepted")
            self.assertEqual(b.consider(intent("XAGUSD","h")),"global_risk_budget")
        self.assertLessEqual(b.peak_risk,.0075)
        self.assertLessEqual(b.peak_group,.005)

    def test_tick_drawdown_latches_recovered_book(self):
        b=p.Allocation(0,3*p.DAY,1.)
        b.mark(np.array([10100.,9400.,10000.]),0)
        self.assertTrue(b.day_blocked)
        self.assertTrue(b.dd_blocked)
        self.assertGreater(b.drawdown,.06)
        b.advance(p.DAY)
        self.assertFalse(b.day_blocked)
        self.assertTrue(b.dd_blocked)

    def test_frequency_includes_empty_calendar_days(self):
        result=p.period_stats(pd.DataFrame(),p.BOUNDS[3],p.BOUNDS[4])
        self.assertEqual(result["frequency"]["zero_days"],92)
        self.assertEqual(result["frequency"]["distribution"],{"0":92})


if __name__=="__main__":main()
