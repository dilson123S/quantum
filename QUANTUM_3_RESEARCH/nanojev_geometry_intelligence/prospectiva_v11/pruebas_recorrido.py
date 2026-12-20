"""Funcionales con reloj aislado, receptor y cotizaciones de prueba. Solo SQLite en memoria."""
import sys,unittest,copy,contextlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import competir as x
from competir import *
from pruebas import Sim
from unittest.mock import patch
class Recorrido(unittest.TestCase):
 def setUp(self):
    self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close);schema(self.db)
    self.t=t=1797612900000;self.ms=t+125
    self.cfg={'rules':'fixture','start':t-5000}
    b=dict(start=9973.43,balance=9973.43,opening=10000,high=10002.62,streak=2,day=day(t),stop='',daily=False,pos=[],maxdd=0.)
    seed(self.db,b,self.cfg)
    def sleep(sec):self.ms+=max(1,round(sec*1000))
    self.api=Sim();self.api.spec=lambda name:None
    self.api.tick=lambda name:NS(time_msc=t+1000,bid=7318.94,ask=7319.30)
    self.api.path=[(t+1000,731894,731930)]
    self.obj={'transport':{'chunk':'fixture'},'decisions':[dict(symbol=s,expert='V1',model=MODEL,id=f'N|{t*10+i}|{0 if i!=2 else -1}',side=0 if i!=2 else -1,
       request=t,origin=t,sealed=t+72,commit=t+102,seen=t+110,producer_available=t+41,atr=935.4,proof_ok=True,selector_verified=True,buy=-.02,sell=.11 if i==2 else .07) for i,s in enumerate(SY)]}
    m=contextlib.ExitStack();self.addCleanup(m.close)
    for a,k,v in [(x,'now',lambda:self.ms),(x.time,'sleep',sleep),(x,'permits',lambda:True),(x,'fetch',lambda t:(self.obj,t+114)),
      (x,'confirm',lambda db,t,obj:obj['decisions']),(x,'context',lambda *args:dict(levels=[[732960,t]],p90=36))]:
        m.enter_context(patch.object(a,k,v))
 def run_case(self):
    for row in self.obj['decisions']:valid_seal(row,self.t)
    cycle(self.db,self.api,self.t,self.cfg)
 def test_common_budget_cycle(self):
    self.run_case();d=self.db
    self.assertEqual(d.execute('select count(*) from forecasts').fetchone()[0],4)
    self.assertEqual(d.execute("select count(*) from decisions where status='open'").fetchone()[0],10)
    self.assertEqual({D(json.loads(raw)['cap']) for raw, in d.execute('select data from decisions')},{D('18.70018125')})
    self.assertTrue(all(b['pos'][0]['entry']==self.t+1000 for b in books(d)))
    self.api.path+=[(self.t+1050,730210,730247),(self.t+1070,736521,736557)]
    self.ms=self.t+2000
    with d:update(d,self.api,self.ms)
    self.assertTrue(all(b['balance']>9973.43 for b in books(d)))
    self.assertEqual(d.execute('select distinct reason from outcomes').fetchall(),[('TP',)])
 def test_false_choice(self):
    self.obj['decisions'][2]['side']=1
    with self.assertRaisesRegex(ValueError,'choice'):self.run_case()
 def test_deadline(self):
    self.ms=self.t+1000
    with patch.object(x,'read',lambda path:dict(phase='fixture',t=self.t)):self.run_case()
    self.assertEqual(self.db.execute('select count(*) from forecasts').fetchone()[0],0)
 def test_changed_price(self):
    self.api.path.insert(0,(self.t+1000,731896,731932))
    self.run_case()
    self.assertEqual(set(r[0] for r in self.db.execute('select status from decisions')),{'unavailable'})
 def test_timeout(self):
    self.api.tick=lambda sym:None
    self.run_case()
    self.assertEqual(self.db.execute("select count(*) from decisions where status='unavailable'").fetchone()[0],5)
 def test_ghost(self):
    self.run_case()
    with self.assertRaises(sqlite3.IntegrityError):
        self.ms=self.t+200;self.run_case()
    self.assertEqual(self.db.execute("select count(*) from decisions").fetchone()[0],10)
 def test_no_live_authority(self):
    import ast,inspect
    tree=ast.parse(inspect.getsource(x))
    bad={'order_send','order_check','login','symbol_select','train','fit','set_sl','modify'}
    self.assertFalse(any(isinstance(z,ast.Call) and isinstance(z.func,ast.Attribute) and z.func.attr in bad for z in ast.walk(tree)))
if __name__=='__main__':unittest.main(verbosity=2)
