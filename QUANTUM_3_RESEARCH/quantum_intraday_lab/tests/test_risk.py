import unittest
from simulation.portfolio_engine import *
class Risk(unittest.TestCase):
 def test_min(self):
  self.assertEqual(size('XAUUSD',420000,2500,9,10000,0,10000)[1],'minimum')
 def test_round(self):
  v,reason=size('XAUUSD',420000,500,9,10000,0,10000)
  self.assertEqual(v['volume'],.04);self.assertAlmostEqual(v['risk_usd'],20.36)
  self.assertEqual(v['margin'],21.)
  self.assertEqual(size('XAUUSD',420000,500,9,10000,0,20)[1],'margin')
 def test_cash(self):
  self.assertAlmostEqual(monetary('US Tech 100',10,.1),.01)
  self.assertAlmostEqual(monetary('XAUUSD',10,.01),.10)
 def test_caps(self):
  z=dict(instrument='XAUUSD',entry=400000,stop_distance=400,fee=9,slip=0)
  v=dict(instrument='US Tech 100',risk_usd=25,margin=100)
  self.assertEqual(admit_portfolio(z,[v,v],10000)[1],'slots')
  self.assertEqual(admit_portfolio(z,[z],10000)[1],'same')
  self.assertEqual(admit_portfolio(z,[dict(v,risk_usd=50)],10000)[1],'risk')
  self.assertLessEqual(admit_portfolio(z,[v],10000)[0]['risk_usd'],25)

 def test_ledger(self):
  def order(s):
   return dict(instrument=s,strategy='IMPULSE',entry=300000,fee=2,slip=0,stop_distance=200,entry_time=1,exit_time=4,net_ticks=-202,complete=True,opportunity_id=s)
  a,b,c,n=book([order(s) for s in ['US SP 500','Wall Street 30','US Tech 100','US Tech 100']],10000)
  self.assertEqual(len(a),2);self.assertEqual(n,1);self.assertEqual(len(b),2)
  self.assertEqual(a[-1]['correlated_US'],2)
  self.assertLessEqual(a[-1]['total_risk'],.005)
  self.assertAlmostEqual(c,10000-2*12.3*2.02)
