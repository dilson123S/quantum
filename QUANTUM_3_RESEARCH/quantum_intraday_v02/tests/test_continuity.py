import unittest,ast
from types import SimpleNamespace as Obj
from base import *
from events import decide,admit3,stream3
from portfolio import duplicate
from audit import label,paths
from statistics02 import link
from strategies.q_impulse import trigger
from simulation.position_engine import close
from common import E

def bar(o=90,c=99,h=99,l=85,t=1,atr=10):
 return Obj(open=o,close=c,high=h,low=l,clv=.5 if h==l else (c-l)/(h-l),atr=atr,close_time=t)
def setup(s=1):return dict(direction=s,lo=0,hi=100,edge=0 if s>0 else 100,retraced=False)
def flip(b):return bar(100-b.open,100-b.close,100-b.low,100-b.high,b.close_time,b.atr)

class Rules(unittest.TestCase):
 def test_constants(self):
  self.assertEqual(S['IMPULSE'],dict(momentum=1.5,er=.45,body=.7,clv=.75,trigger=.65,retracement=[.25,.6],maxbars=6,pad=.15,target=1.5,ttl=90))
  self.assertEqual((S['geometry'],S['relative_cost']),([.6,2],.1))
  self.assertEqual((E['seed'],E['replicas']),(4711,10000))
 def test_shallow_boundary(self):
  for low,flag in ((90,True),(91,False),(75.01,True)):
   z=setup()
   self.assertIsNone(decide(z,bar(l=low),[bar()],1,'V1'))
   self.assertEqual(z['retraced'],flag)
  self.assertEqual(decide(setup(),bar(l=75),[],1,'V1'),'reaches_25')
 def test_symmetry(self):
  for side in (-1,1):
   z=setup(side);a,b=bar(l=88),bar(c=103,h=104,l=89,t=2)
   if side<0:a,b=flip(a),flip(b)
   self.assertIsNone(decide(z,a,[a],1,'V1'))
   self.assertEqual(decide(z,b,[a],2,'V1'),(side,86.5 if side>0 else 13.5,0.))
 def test_v0_does_not_cancel_at_quarter(self):
  z=setup();self.assertIsNone(trigger(z,bar(l=75),bar(),1,'base'));self.assertTrue(z['retraced'])
 def test_v2_prior_bar(self):
  for d in (-1,1):
   z=setup(d);a,b,c=bar(l=76),bar(l=40,h=101,c=100),bar(c=104,h=105,l=78,t=2)
   if d<0:a,b,c=flip(a),flip(b),flip(c)
   self.assertIsNone(decide(z,b,[a]*3,1,'V2'))
   self.assertEqual(decide(z,c,[a,a,b],2,'V2'),(d,38.5 if d>0 else 61.5,0.))
 def test_v2_break_highest(self):
  z=setup();decide(z,bar(l=70),[],1,'V2')
  self.assertIsNone(decide(z,bar(c=101,h=102),[bar(h=104),bar(),bar()],2,'V2'))
  self.assertEqual(decide(z,bar(),[bar()]*3,30,'V2'),'expired')
 def test_reject_deep(self):
  self.assertEqual(decide(setup(),bar(l=39.99),[],1,'V2'),'too_deep')
 def test_fault(self):
  z=setup();decide(z,bar(l=65),[],1,'V2')
  self.assertEqual(decide(z,bar(),[bar()]*2,2,'V2'),'coverage')
 def test_block_future(self):
  for name in ('MetaTrader5','evolution'):
   with self.assertRaises(PermissionError):sys.audit('import',name)
  with self.assertRaises(PermissionError):sys.audit('sqlite3.connect','user.db')
 def test_lock(self):
  signed();verify_old()
  self.assertEqual(CFG['instruments'],['US Tech 100','US SP 500'])

class Execution(unittest.TestCase):
 def setUp(self):
  self.t=day('2026-06-15')*DAY+12*60*M
  self.r=dict(instrument=TARGET[0],strategy='IMPULSE',side=1,timestamp=self.t,arm='base',stop_ref=9700.,atr=300.)
 def q(self,spread=10,delay=1000):
  return (self.t+np.array([50,delay,delay+5]),np.array([9999,10000-spread,9600]),np.array([10009,10000,9610]))
 def test_clock(self):
  for f,h in [(admit,90),(admit3,54),(admit,90)]:
   a=f(self.r,self.q());self.assertEqual(a['expiry'],self.t+1000+h*M)
   self.assertEqual(a['take_profit'],10450);self.assertEqual(a['idx'],1)
 def test_quote(self):self.assertEqual(admit(self.r,self.q(delay=5001))['reason'],'no_quote')
 def test_cost(self):
  self.assertEqual(admit(self.r,self.q(28))['reason'],'')
  self.assertEqual(admit(self.r,self.q(29))['reason'],'cost')
 def test_geometry(self):
  for w in (180,600):self.assertEqual(admit(dict(self.r,stop_ref=10000-w),self.q())['reason'],'')
  for w in (179,601):self.assertEqual(admit(dict(self.r,stop_ref=10000-w),self.q())['reason'],'geometry')
 def test_gap_stop_fee(self):
  q=self.q();f=admit(self.r,q);z=close(self.r,f,q)
  self.assertEqual(z['exit_price'],9600);self.assertEqual(z['net_ticks'],-402)
 def test_censor(self):
  q=self.q();q[0][-1]+=M
  self.assertFalse(close(self.r,admit(self.r,q),q)['complete'])
 def test_duplicate(self):
  a=dict(setup=self.t,instrument=TARGET[0],side=1,version='V0')
  self.assertTrue(duplicate(a,dict(a,version='V2')))
  self.assertTrue(duplicate(a,dict(a,version='V3',setup=self.t+3*M)))
  self.assertFalse(duplicate(a,dict(a,version='V3',setup=self.t+4*M)))
  self.assertFalse(duplicate(a,dict(a,instrument=TARGET[1])))
 def test_holm(self):
  np.testing.assert_allclose(holm([.02,.005,.5]),[.04,.015,.5])
 def test_label(self):
  self.assertEqual(label('expired',{'depth':.25},{}),('technical','no_confirmation'))
  self.assertEqual(label('geometry',{},dict(stop_distance=25,atr=10)),('economic','geometry_high'))
