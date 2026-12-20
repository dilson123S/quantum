from features.regime import *
import unittest
class Causal(unittest.TestCase):
 def frames(self):
  v={}
  for t in [5,15,60]:
   n=6000//t;a=np.arange(n,dtype=float)+50+np.sin(np.arange(n))
   v[t]=pd.DataFrame(dict(complete=True,timeframe=t,close_time=(np.arange(n)+1)*t*M,high=a+3,low=a-3,close=a,open=a-.5))
  return v
 def test_truncate(self):
  f=self.frames();x=panel(f)
  for n in [603,781,987]:
   y=panel({k:v.loc[v.close_time<=x.close_time[n]] for k,v in f.items()})
   pd.testing.assert_frame_equal(x.iloc[:n+1],y)
 def test_missing(self):
  f=self.frames();f[60].loc[50,'complete']=False
  z=panel(f);self.assertTrue(np.isnan(z.close60.iloc[611]))
  self.assertFalse(np.isnan(z.close60.iloc[610]))
