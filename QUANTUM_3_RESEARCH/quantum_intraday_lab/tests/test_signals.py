from strategies.base_strategy import *
from types import SimpleNamespace
import unittest
T=day('2026-02-03')*DAY+12*60*M
def bar(n=0,**kw):
 b=dict(instrument='XAUUSD',close_time=T+5*M*n,atr=10.,er=.55,er15=.2,ema20=104,close=120,open=109,low=107,high=121,hi3=120,lo3=100,body=1.,clv=.85,slope15=.2,slope60=.4,close60=101,ema5060=95,mom3=1.7,mom6=2.,mom12=3.,compression=1.,z=0.,mu=102,sd=7,hi12=122,lo12=101,median_spread=1.)
 b.update(kw)
 return SimpleNamespace(**b)
def mirror(v):
 x=vars(v).copy()
 for key in ('close','open','ema20','close60','ema5060','mu'):x[key]=300-x[key]
 for a,b in [('low','high'),('lo3','hi3'),('lo12','hi12')]:x[a],x[b]=300-x[b],300-x[a]
 for key in ['mom3','mom6','mom12','slope15','slope60','z']:x[key]=-x[key]
 x['clv']=1-x['clv']
 return SimpleNamespace(**x)
class Machines(unittest.TestCase):
 def symmetry(self,k,x,sl,policy='base'):
  y=next(stream(x,k,policy));v=next(stream(list(map(mirror,x)),k,policy))
  self.assertEqual(y['state'],'ENTRY_REQUESTED')
  self.assertEqual(y['side'],-v['side']);self.assertAlmostEqual(y['stop_ref'],sl)
  self.assertAlmostEqual(sl+v['stop_ref'],300)
  self.assertEqual(y['timestamp'],x[-1].close_time)
  return y
 def test_impulse(self):
  b=[bar(),bar(1,low=112,high=118,close=115),bar(2,low=113,close=121)]
  v=self.symmetry('IMPULSE',b,110.5)
  self.assertEqual(json.loads(v['initial'])['lo'],100)
  self.assertEqual(len(list(stream(b,'IMPULSE','base'))),1)
 def test_reverse(self):
  b=[bar(z=-2.3,low=80,close=86),bar(1,low=78,close=95,open=83,mu=300)]
  self.assertEqual(self.symmetry('REVERSION',b,76)['target_ref'],102)
 def test_compress(self):
  b=[bar(compression=.7),bar(1,close=125,high=130,low=120,hi12=130)]
  self.symmetry('EXPANSION',b,118.5)
  self.symmetry('EXPANSION',b+[bar(2,low=122,close=124)],118.5,'retest')
 def test_recovery(self):
  eng=q_impulse
  z=eng.detect(bar(),'base');x=bar(1,low=112,high=118,close=115)
  self.assertIsNone(eng.trigger(z,x,bar(),1,'base'))
  self.assertEqual(eng.trigger(json.loads(serial(z)),bar(2,low=115),x,2,'base'),(1,110.5,0.))
 def test_expire(self):
  b=[bar()]+[bar(i,low=116) for i in range(1,7)]
  self.assertEqual(next(stream(b,'IMPULSE','base'))['reason'],'expired')
  self.assertEqual(next(stream([bar(),bar(2)],'IMPULSE','base'))['reason'],'coverage')
  self.assertEqual(next(stream([bar(),bar(1,low=106)],'IMPULSE','base'))['reason'],'too_deep')
  self.assertEqual(next(stream([bar(z=-2.)]+[bar(i,clv=.4) for i in range(1,4)],'REVERSION','base'))['reason'],'expired')
 def test_absent(self):
  self.assertIsNone(q_expansion.detect(bar(),'base'))
  self.assertIsNone(q_reversion.detect(bar(z=-2.7,er15=.4),'base'))
  self.assertIsNotNone(q_reversion.detect(bar(z=-2.7,er15=.4),'no_regime'))
