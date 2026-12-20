"""Regression tests for causal spread/carry estimates and rejection of missing inputs."""
import unittest
import numpy as np
from .costs import estimate,bars_ref,market


class CostsTest(unittest.TestCase):
    def test_future_spreads_excluded(self):
        b=market.pd.read_pickle(market.CACHE/'US SP 500_15.pkl')
        ref=bars_ref('US SP 500',15)
        idx=ref.dropna().index[400]
        previous=b[(b.index<idx)&(b.index.hour//4==idx.hour//4)].tail(64)
        self.assertAlmostEqual(previous.spread.median(),ref.loc[idx])

    def test_unknown_and_stress(self):
        args=('XAUUSD',1,4000.,4000.4,5.,1.5,.3,1793455200000,240,4000.)
        out=estimate(*args)
        self.assertGreater(out['expected_cost_r'],0)
        self.assertGreater(estimate(*args,cost=2)['expected_cost_r'],out['expected_cost_r'])
        self.assertFalse(estimate(*args[:6],None,*args[7:])['allow_cost'])

if __name__=='__main__':unittest.main()
