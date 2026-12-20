from observer.logic import *
import unittest,ast
from types import SimpleNamespace
def ticks(t):
 x=np.arange(t-FIVE+1000,t,5000);p=3000000+np.arange(len(x),dtype='i8')
 return x,p,p+10
class Observe(unittest.TestCase):
 def setUp(self):
  self.db=dbopen(':memory:');self.s=TARGET[0]
  self.t=day('2026-12-16')*DAY+12*60*M
 def tearDown(self):self.db.close()
 def test_atomic(self):
  t=self.t;q=ticks(t)
  for j in range(2):
   with self.db:evaluate(self.db,self.s,t,q,lambda:t+100)
  self.assertEqual(self.db.execute('SELECT action FROM evaluations').fetchall(),[('warmup',)])
  np.testing.assert_equal(chunks(self.db,self.s,t-FIVE,t),q)
  self.assertEqual(get(self.db,'cursor'+self.s),t)
 def test_clock(self):
  self.assertTrue(eligible(day('2026-12-16')))
  for d in ('2026-12-25','2026-12-19','2027-07-05','2028-01-04'):self.assertFalse(eligible(day(d)))
 def test_bad_coverage(self):
  t=self.t
  with self.db:evaluate(self.db,self.s,t,tuple(np.array([],dtype='i8') for i in range(3)),lambda:t)
  self.assertEqual(self.db.execute('SELECT count(*) FROM gaps').fetchone()[0],1)
 def test_sealed(self):
  db=self.db;s=self.s;t=self.t
  req=dict(timestamp=t,setup=t-2*FIVE,instrument=s,arm='base',side=1,atr=400.,stop_ref=2999600.,target_ref=0.,strategy='IMPULSE')
  q=ticks(t+FIVE)
  with db:
   put(db,'request'+s,dict(stamp=t+340,r=req))
   settle_request(db,s,lambda *_:q,lambda:t+6000)
  self.assertEqual(get(db,'open'+s)['fill']['entry_time'],t+1000)
  newq=(q[0],q[1].copy(),q[2].copy());newq[1][2:]+=800;newq[2][2:]+=800
  with db:evaluate(db,s,t+FIVE,newq,lambda:t+FIVE+1)
  self.assertIsNone(get(db,'open'+s))
  self.assertEqual(json.loads(db.execute("SELECT p FROM events WHERE stage='outcome'").fetchone()[0])['exit_reason'],'TAKE_PROFIT')
 def test_delay(self):
  t=self.t
  put(self.db,'request'+self.s,dict(stamp=t+1200,r=dict(timestamp=t,setup=t-FIVE)))
  settle_request(self.db,self.s,lambda *_:self.fail(),lambda:t+7000)
  self.assertIn('late_seal',self.db.execute('SELECT p FROM events').fetchone()[0])
 def test_import_allowlist(self):
  for p in [L/'observe.py',L/'observer/logic.py',L/'observer/feed.py']:
   tree=ast.parse(p.read_bytes())
   for node in ast.walk(tree):
    if isinstance(node,ast.ImportFrom) and node.module=='MetaTrader5':
     self.assertEqual({c.name for c in node.names},set('initialize terminal_info account_info symbol_info copy_ticks_range shutdown COPY_TICKS_ALL ACCOUNT_TRADE_MODE_DEMO'.split()))
    if isinstance(node,ast.Call):self.assertNotIn(getattr(node.func,'attr',''),{'order_send','order_check','login','symbol_select'})
    if isinstance(node,ast.Import):self.assertNotIn('MetaTrader5',[k.name for k in node.names])
