from simulation.position_engine import *
from simulation.execution_engine import rounded
from data.session_calendar import day
import unittest
T=day('2026-01-06')*DAY+10*3600000
def req(side=1,stop=10000):
 return dict(strategy='IMPULSE',arm='base',instrument='XAUUSD',atr=200,side=side,timestamp=T,stop_ref=stop,target_ref=0,setup=T-300000,day=T//DAY,period='A',session='Europa',opportunity_id='u',paired='',census='eligible')
def tape0(events):
 return tuple(np.array(x,dtype=np.int64) for x in zip(*[(T+t,b,b+6) for t,b in events]))
def check(r,events):
 q=tape0(events)
 f=admit(r,q)
 assert not f['reason'],f
 return f,close(r,f,q)
class Execution(unittest.TestCase):
 def test_first(self):
  f,z=check(req(),[(0,9990),(999,10001),(1000,10194),(1200,10510),(1200,9900)])
  self.assertEqual(f['entry'],10200);self.assertEqual(z['exit_reason'],'TAKE_PROFIT')
  self.assertEqual(z['exit_price'],10500);self.assertAlmostEqual(z['net_r'],1.455)
  self.assertAlmostEqual(z['gross_r']-z['limit_r']-z['spread_r']-z['fee_r'],z['net_r'])
 def test_sl(self):
  f,z=check(req(),[(1000,10194),(1100,9950),(1200,10500)])
  self.assertEqual(z['exit_price'],9950);self.assertAlmostEqual(z['net_r'],-259/200)
 def test_sell(self):
  f,z=check(req(-1,10400),[(1000,10200),(1400,9899),(1800,9894)])
  self.assertEqual(z['exit_price'],9900);self.assertEqual(z['exit_time'],T+1800)
  self.assertAlmostEqual(z['net_r'],1.455)
 def test_sell_gap(self):
  f,z=check(req(-1,10400),[(1000,10200),(1010,10401)])
  self.assertEqual(z['exit_price'],10407)
 def test_missing(self):
  f,z=check(req(),[(1000,10194),(62000,10500)])
  self.assertEqual(z['exit_reason'],'DATA_FAILURE')
  self.assertEqual(admit(req(),tape0([(5600,10000)]))['reason'],'no_quote')
 def test_frozen(self):
  q=tape0([(1000,10194),(3000,10214),(3100,10512)])
  a=admit(req(),q);b=admit(req(),q,True,a)
  self.assertEqual(b['entry'],10223);self.assertEqual(b['take_profit'],a['take_profit'])
  self.assertEqual(b['expiry'],a['expiry']);self.assertEqual(b['fee'],13.5)
  v=close(req(),b,q,True,a)
  self.assertAlmostEqual(v['net_r'],(10499-10223-13.5)/200)
  self.assertNotEqual(admit(req(),q,True)['take_profit'],a['take_profit'])
 def test_overlap(self):
  a=req();b=dict(a,opportunity_id='v',timestamp=T+1)
  t,r,p,h=run_rows([a,b],lambda *x:tape0([(1000,10194),(1100,10200),(3000,10214),(3300,10512)]))
  self.assertEqual(sum(x['scenario']=='base' for x in t),1)
  self.assertIn('occupied',[x['reason'] for x in r])
 def test_timeout(self):
  q=[(1000+i*M,10194) for i in range(91)]
  f,z=check(req(),q)
  self.assertEqual(z['exit_reason'],'TIME_EXIT');self.assertAlmostEqual(z['net_r'],-15/200)
 def test_reject(self):
  self.assertEqual(admit(req(stop=10100),tape0([(1000,10194)]))['reason'],'geometry')
  self.assertEqual(admit(req(stop=10070),tape0([(1000,10194)]))['reason'],'cost')
  self.assertEqual(admit(dict(req(),instrument='Wall Street 30'),tape0([(1000,10194)]))['reason'],'contract')

 def test_control_csv(self):
  # El lector que prepara la ejecución declara los vacíos numéricos de ambos brazos.
  import pandas as pd,io
  csv=io.StringIO("arm,unit_sl,unit_tp\nbase,,\nrandom,1.0,1.5\n")
  v=pd.read_csv(csv,keep_default_na=False,na_values={'unit_sl':[''],'unit_tp':['']})
  a=dict(req(),**v.iloc[1].to_dict())
  x=admit(a,tape0([(1000,10194)]))
  self.assertEqual(x['stop_loss'],10000)
 def test_rejection_rr(self):
  a=dict(req(),strategy='REVERSION',target_ref=10462)
  self.assertEqual(admit(a,tape0([(1000,10194)]))['reason'],'rr')
 def test_no_new_path(self):
  q=tape0([(1000,10194),(1500,9990),(3000,10214)])
  a=admit(req(),q)
  self.assertEqual(admit(req(),q,True,a)['reason'],'crossed_before_fill')
 def test_mirrored(self):
  f=admit(dict(req(-1),arm='opposite',stop_ref=10000),tape0([(1000,10194)]))
  self.assertEqual(f['stop_loss'],10394)
  self.assertEqual(f['take_profit'],9894)
