import sys,unittest,tempfile,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import competir as x
from competir import *
class Sim:
    def identity(self):return None
    def order_calc_profit(self,k,s,v,p,z):
        from decimal import ROUND_HALF_UP
        return -float((D(str(v))*abs(D(str(p))-D(str(z)))*TERMS[s]['contract']).quantize(D('.01'),rounding=ROUND_HALF_UP))
    def order_calc_margin(self,k,s,v,p):return round(v*p*TERMS[s]['contract']/TERMS[s]['leverage'],2)
    def tape(self,name,lo,hi):return [u for u in self.path if lo<=u[0]<=hi]
class Tests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.p=Path(self.tmp.name)/'tmp.sqlite'
    self.db=sqlite3.connect(self.p);self.addCleanup(lambda:self.db.close());schema(self.db)
    self.t=1797612900000
    self.api=Sim();self.b=dict(start=9975.02,balance=9975.02,opening=10000,high=10002.62,streak=1,day=day(self.t),stop='',daily=False,pos=[],maxdd=0.)
    seed(self.db,self.b,dict(start=self.t-1,rules='r'))
    self.q=dict(source=self.t+1050,bid=731894,ask=731930)
    self.r=dict(symbol='US SP 500',request=self.t,id='f1',side=-1,atr=935.4)
    self.ctx=dict(levels=[[732900,self.t]],p90=36)
 def start(self):
    with self.db:admit(self.db,self.api,self.r,self.q,self.ctx,False)
    self.api.path=[(self.q['source'],731894,731930)]
 def test_distancia_atr_sintetica(self):
    self.start();p=books(self.db)[0]['pos'][0]
    self.assertEqual((p['lots'],p['sl'],p['tp'],p['risk']),(2.5,732829,730491,24.33))
    self.assertEqual((D('7328.29')-D('7318.69')+D('.02'))*D('2.50'),D('24.050'))
 def test_g0_original_do_not_recompute_historical_tp(self):
    g=dict(sl=732829,tp=730499)
    sol=size(self.api,'US SP 500',-1,self.q,g,D('24.937550'),D('9975.02'))
    self.assertEqual((sol['tp'],str(sol['reference_original']),D(sol['s4']['next_risk'])),(730499,'2.6',D('25.302')))
 def test_comun(self):
    self.start();a=[json.loads(r[0]) for r in self.db.execute('select data from decisions')]
    self.assertEqual(len(a),10)
    self.assertEqual(len(set((v['cap'],v['free'],v['valuation']['reserve_ticks'],v['valuation']['tp']) for v in a)),1)
    self.assertTrue(all(D(p['valuation']['reserved_risk'])<=D(p['cap']) for p in a))
    self.assertEqual(len(set(v['valuation']['sl'] for v in a)),4)
 def test_revision(self):
    self.start();self.api.path[0]=(self.t+1050,731895,731930)
    with self.db:update(self.db,self.api,self.t+3000)
    self.assertTrue(all(b['stop']=='coverage:revised_quote' for b in books(self.db)))
    self.assertEqual(self.db.execute('select count(net) from outcomes').fetchone()[0],0)
 def test_pares(self):
    self.start();self.api.path.extend([(self.t+1110,732799,732830),(self.t+1120,730421,730452)])
    with self.db:update(self.db,self.api,self.t+3000)
    self.assertEqual(self.db.execute('select count(*) from outcomes').fetchone()[0],10)
    b=books(self.db);self.assertTrue(b[0]['balance']<9975<b[-1]['balance'])
    self.assertEqual(self.db.execute('select reason from outcomes where mode="G2"').fetchone()[0],'TP')
    self.assertEqual(self.db.execute('select price from outcomes where mode="G0"').fetchone()[0],732830)
 def test_reserva_compra_venta(self):
    for sym in SY:
        for side in [1,-1]:
            q=dict(source=self.t+1010,bid=360000,ask=360020)
            px=360020 if side==1 else 360000
            z=size(self.api,sym,side,q,dict(sl=px-side*800,tp=px+side*1200),D(25),D(10000))
            self.assertEqual(D(z['s4']['adverse_entry'])*100,px+side*20)
            self.assertLessEqual(D(z['reserved_risk']),25)
 def test_racha(self):
    b=copy.deepcopy(self.b);b['streak']=2;b['balance']=9973.43
    self.assertEqual(allowance(b,self.t,'XAUUSD')[0],D('18.70018125'))
    b['high']=11000
    with self.assertRaises(ValueError):allowance(b,self.t,'XAUUSD')
 def test_instrumentos(self):
    self.start()
    # Patrimonio tras marcar el spread y los costes. Con el fill confirmado se descuenta el riesgo al precio efectivo.
    expected=(D('9975.02')-D('0.38')*D('2.5'))*D('0.0025')-(D('23.38')+D('0.05'))
    self.assertEqual(allowance(books(self.db)[0],self.t,'US Tech 100')[0],expected)
    self.assertGreater(allowance(books(self.db)[0],self.t,'XAUUSD')[0],20)
 def test_sin_duplicar(self):
    self.start()
    with self.assertRaises(sqlite3.IntegrityError):self.start()
    self.assertTrue(all(len(b['pos'])==1 for b in books(self.db)))
 def test_restaurar(self):
    self.start();self.db.close();self.db=sqlite3.connect(self.p)
    self.assertEqual(len(books(self.db)),5)
    self.assertTrue(all(len(b['pos'])==1 for b in books(self.db)))
    self.api.path.append((self.t+2300,730421,730452))
    with self.db:update(self.db,self.api,self.t+3000);update(self.db,self.api,self.t+3500)
    self.assertEqual(self.db.execute('select count(*) from outcomes').fetchone()[0],10)
 def test_geometria(self):
    ctx={'levels':[[999,self.t]],'p90':1}
    self.assertEqual(geometry('G2',1000,1,12,ctx)['fallback'],'under075')
    ctx['levels']=[[950,self.t]]
    self.assertEqual(geometry('G2',1000,1,12,ctx)['fallback'],'over3')
    ctx['levels']=[[995,self.t]]
    self.assertEqual(geometry('G2',1000,1,8,ctx)['sl'],993)
 def test_reloj(self):
    self.start()
    for b in books(self.db):
        self.assertEqual(exit_rule(b['pos'][0],self.t+3600000,731894,731930)[0],'TIME60' if b['mode']=='TIME60' else None)
 def test_brecha(self):
    self.start()
    with self.db:update(self.db,self.api,self.t+62000)
    self.assertTrue(all(b['stop'] for b in books(self.db)))
    self.assertEqual(self.db.execute('select count(net) from outcomes').fetchone()[0],0)
 def test_pivot(self):
    seq=[[0,i,0,100,v] for i,v in enumerate([4,3,2,3,6])]
    self.assertEqual(pivots(seq[:-1],1),[])
    self.assertEqual(pivots(seq,1),[[2,4]])
    seq[0][4]=2;self.assertEqual(pivots(seq,1),[])
 def test_seal_time(self):
    with self.assertRaises(ValueError):seal(self.db,self.t,{},self.t,dict(start=self.t-1))
    self.assertEqual(self.db.execute('select count(*) from cuts').fetchone()[0],0)
 def test_presupuesto(self):
    for cap,free in [(1,1),(0,10000),(25,0)]:
        with self.assertRaises(ValueError):size(self.api,'XAUUSD',-1,self.q,dict(sl=732829,tp=730499),D(cap),D(free))
 def test_interruption(self):
    self.db.execute('insert into forecasts values(?,?,?,?,?,?)',('f1',self.t,0,-1,self.t+531,pack(self.r)))
    skip_pending(self.db);skip_pending(self.db)
    self.assertEqual(self.db.execute('select count(*) from decisions where status="unavailable"').fetchone()[0],5)
if __name__=='__main__':unittest.main(verbosity=2)
