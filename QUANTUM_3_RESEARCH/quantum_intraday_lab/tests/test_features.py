import unittest,numpy as np,pandas as pd
from features.regime import *
class Variables(unittest.TestCase):
 def test_wilder(self):
  z=pd.DataFrame(dict(open=[8,10,12],high=[9,10,13],low=[7,9,11],close=[8,9,11]))
  self.assertEqual(tr(z).tolist(),[2,2,4])
  a=wilder(pd.Series([2]*14+[16]))
  self.assertEqual(a.iloc[13],2);self.assertEqual(a.iloc[-1],3)
 def test_er(self):
  self.assertAlmostEqual(efficiency(pd.Series([1.,3.,2.,4.]),3).iloc[-1],3/5)
  self.assertEqual(efficiency(pd.Series([2.]*13)).iloc[-1],0)
 def test_z(self):
  mu,sd,z=deviation(pd.Series([1.,2.,3.]),3)
  self.assertAlmostEqual(z.iloc[-1],(1.5)**.5);self.assertAlmostEqual(sd.iloc[-1],(2/3)**.5)
 def test_compression(self):
  v=compression(pd.Series([2.]*50+[4.]*50+[12.]))
  self.assertTrue(np.isnan(v.iloc[-2]));self.assertEqual(v.iloc[-1],4)
 def test_clv(self):
  self.assertEqual(clv(pd.DataFrame(dict(high=[1],low=[1],close=[1])))[0],.5)
