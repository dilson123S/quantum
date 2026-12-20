import unittest
from validation.statistical_tests import *
from validation.walk_forward import draw
class Statistical(unittest.TestCase):
 def test_holm(self):
  np.testing.assert_allclose(holm([.04,.01,.03]),[.06,.03,.06])
 def test_common(self):
  a=weights(3);self.assertTrue(np.array_equal(a,weights(3)))
  self.assertTrue((a.sum(axis=1)==3).all())
  e=estimate(np.array([1,1,1]),np.ones(3),a)
  self.assertEqual(e['low'],1)
 def test_max_drawdown(self):
  z=pd.DataFrame([dict(net_r=1.,min_mark_r=-.2,max_mark_r=1.5,within_dd_r=.5),dict(net_r=-1.,min_mark_r=-1,max_mark_r=.1,within_dd_r=1.1)])
  self.assertEqual(draw(z),(1.,1.5,1))
