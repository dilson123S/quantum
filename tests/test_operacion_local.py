"""Ejecutar con python -I -B tests/test_operacion_local.py."""
import sys, unittest, sqlite3, tempfile
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"evolution23"))
import local_watch as w
import local_performance as p

class TestLocal(unittest.TestCase):
    def test_power(self):
        rows=w.periods([(100,'apagado_voluntario'),(300,'arranque'),(400,'reinicio'),(600,'arranque'),
                        (900,'suspension'),(1100,'reanudar')])
        self.assertEqual(rows,[(100,300,'apagado_voluntario'),(400,600,'reinicio'),(900,1100,'suspension')])
        self.assertEqual(w.periods([(15,'arranque')]),[])
        self.assertEqual(w.periods([(1,'suspension')]),[])
        self.assertEqual(w.classify({},False),'sin_evidencia')
        self.assertEqual(w.classify({'hold':True},False),'proteccion')
        self.assertEqual(w.classify({'fault':'MemoryError'},False),'recursos')
        self.assertEqual(w.classify({'fault':'RuntimeError bad schema'},False),'fallo_interno')
        self.assertEqual(w.classify({'fault':'wrong_terminal'},False),'sin_evidencia')
        self.assertEqual(w.classify({'fault':'wrong_terminal:disconnected'},False),'desconexion')
        self.assertEqual(w.classify({'fault':'time_sources timed out'},False),'reloj')
        self.assertEqual(w.classify({'fault':'stale_quote'},True),'mercado_cerrado')
    def test_seals(self):
        self.assertTrue(p.timely(1000,1001,1030,990))
        for case in [(1000,999,1050,900),(1000,1080,1050,900),(1000,1000,1300,290),(1000,1001,1030,1000)]:
            self.assertFalse(p.timely(*case))
        self.assertFalse(p.received([],1000))
        rows=[dict(origin=1000,expert='V1',symbol=s,proof_ok=True,selector_verified=True,
                   sealed=1020,commit=1040,seen=1250) for s in w.SY]
        self.assertTrue(p.received(rows,1000))
        self.assertFalse(p.received(rows[:3]+[rows[1]],1000))
        rows[0]['seen']=2000
        self.assertFalse(p.received(rows,1000))
    def test_session(self):
        d=p.ms('2026-12-17T18:20:00-05:00')
        self.assertEqual(p.session(d),p.session(d+10*3600000))
        self.assertNotEqual(p.localday(d),p.localday(d+10*3600000))
        self.assertNotEqual(p.session(d),p.session(d-3600000))
    def test_counts(self):
        t=p.ms('2026-12-17T10:00:00-05:00')
        a={t,t+w.M5}
        trades=[(t,t+40,7.),(t+w.M5,t+w.M5+200,-3.),(t+2*w.M5,None,None)]
        # Tres fechas completas de Bogotá. Empezar a las 10 y sumar 72 h toca cuatro fechas.
        r=p.metrics(t-10*3600000,t-10*3600000+3*w.DAY,a,trades)
        self.assertEqual(p.metrics(t,t+3*w.DAY,a,trades)['days'],4)
        self.assertEqual((r['days'],r['active'],r['fills'],r['matched']),(3,1,3,2))
        self.assertEqual((r['per_day'],r['per_hour'],r['per_session']),(1,12,2))
        self.assertEqual((r['net'],r['closed'],r['dd']),(4.,2,3.))
        self.assertIsNone(p.metrics(t,t+1,set(),[])['per_hour'])
        self.assertIsNone(p.metrics(t,t+1,set(),[])['net'])
        self.assertEqual(p.metrics(t,t+w.M5,a,trades)['closed'],1)
    def test_calendar(self):
        self.assertTrue(w.closed('XAUUSD',p.ms('2026-12-17T22:30:00+00:00')))
        self.assertFalse(w.closed('XAUUSD',p.ms('2026-12-17T20:30:00+00:00')))
        self.assertTrue(w.closed('US Tech 100',p.ms('2026-12-19T11:00:00+00:00')))
    def test_voluntary_gap_has_priority(self):
        t=p.ms('2026-12-17T05:00:00-05:00')
        slots={t:dict(V1='late',receipt='sin_acuse'),t+w.M5:dict(V1='late',receipt='sin_acuse')}
        p.annotate(slots,[],[dict(**{'from':p.stamp(t),'until':p.stamp(t+w.M5)})],
                   {t//60000:dict(cause='fallo_interno')})
        self.assertEqual(slots[t]['causa_V1'],'apagado_voluntario')
        self.assertEqual(slots[t+w.M5]['causa_V1'],'tardia_sin_atribuir')
    def test_power_evidence(self):
        def code(name,action):
            xml=f'<Event><System><Provider Name="User32"/><EventID>1074</EventID></System><EventData><Data Name="param1">{name}</Data><Data Name="param5">{action}</Data></EventData></Event>'
            return w.event_code(w.ET.fromstring(xml))
        self.assertEqual(code('Explorer.exe','Apagado'),'apagado_voluntario')
        self.assertEqual(code('WindowsUpdate','reiniciar'),'reinicio')
        self.assertEqual(code('servicio.exe','Apagado'),'cierre_windows')
        self.assertEqual(w.classify({'fault':'ValueError memory'}),'recursos')
    def test_no_credit_for_missing_or_pending(self):
        t=100*w.M5
        self.assertIsNone(p.delta(dict(fills=1,net=None,pendientes=1),dict(fills=2,net=20,pendientes=0)))
        r=p.metrics(t,t+60000,{t},[(t-120000,t+5000,3.5),(t,None,None)])
        self.assertEqual((r['net'],r['fills'],r['closed']),(3.5,1,1))
        self.assertIsNone(p.metrics(t,t+60000,{t},[(t,None,None)])['net'])
    def test_ledger_intervals(self):
        events=[(5,'proteccion','D002'),(8,'desconexion','D002'),(10,'reconexion','D002'),
                (11,'proteccion','D002'),(16,'revision_manual','D002')]
        self.assertEqual(p.intervals(events,'proteccion','revision_manual'),[(5,16,'proteccion')])
        self.assertEqual(p.intervals(events,'desconexion','reconexion'),[(8,10,'desconexion')])
    def test_missing_receipt_is_not_a_fill(self):
        slots={0:dict(V1='incomplete_or_off_session',receipt='sin_acuse',sellos_V1=3),
               w.M5:dict(V1='ok',receipt='sin_acuse',sellos_V1=4,propuestas_V1='Venta XAUUSD'),
               2*w.M5:dict(V1='ok',receipt='ok',sellos_V1=4)}
        p.annotate(slots,[],[],{5:dict(flex=False,feed_issues={'XAUUSD':'revision_cotizaciones'},cause='observador_activo')})
        self.assertEqual([d['causa_D002'] for d in slots.values()],['cobertura_incompleta','revision_cotizaciones','ok'])
        self.assertEqual(p.metrics(0,3*w.M5,{2*w.M5},[])['fills'],0)
    def test_common_executions(self):
        totals={(m,b):dict(keys={('id','X',1,2):('V1',1.,9,2.)}) for b in ('B','Flexible') for m in ('HybridV1','HybridP3')}
        self.assertEqual(p.overlap(totals,0,10)[0][1:5],[1,1,1,1])
        self.assertEqual(p.overlap(totals,0,8)[0][1:5],[1,1,1,0])
        totals['HybridP3','B']['keys'][('id','X',1,2)]=('N1',0.5,9,1.)
        self.assertEqual(p.overlap(totals,0,10)[1][1:5],[1,1,1,0])
    def test_protection(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'x.sqlite'
            with sqlite3.connect(path) as c:c.execute('create table t (x)')
            c.close()
            with w.ro(path) as c:
                with self.assertRaises(sqlite3.OperationalError):c.execute('insert into t values(1)')
            with self.assertRaises(sqlite3.OperationalError):
                with w.ro(path.with_name('missing')): pass
            self.assertFalse(path.with_name('missing').exists())
    def test_daily_samples_restart(self):
        events=[(1,'suspension','Windows'),(740000,'reanudar','Windows')]
        slots={300000:{'V1':'late','receipt':'sin_acuse'},600000:{'V1':'late','receipt':'sin_acuse'}}
        p.annotate(slots,events,[],{})
        self.assertTrue(all(row['causa_V1']=='suspension' for row in slots.values()))
        with closing(sqlite3.connect(':memory:')) as c:
            from unittest.mock import patch
            now=1770000000000
            with (patch.object(w,'snapshot',return_value=dict(at=now,flex_state='habilitada',cause='observador_activo')),
                  patch.object(w,'system_events',return_value=events),patch.object(w,'journal',return_value=[]),
                  patch.object(w,'reader_events',return_value=[]),patch.object(w,'market_events',return_value=[])):
                w.collect(c,now,1)
                w.collect(c,now,1)
                w.collect(c,now+3*w.DAY,1)
            self.assertEqual(c.execute('select count(*) from samples').fetchone(),(2,))
            self.assertEqual(c.execute("select count(*) from events where source='Windows'").fetchone(),(2,))
            self.assertEqual(c.execute("select count(*) from events where source='D002 muestreo'").fetchone(),(1,))
    def test_only_context(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'k0_transicion_20261215/memoria/recepcion.sqlite'
            path.parent.mkdir(parents=True)
            with sqlite3.connect(path) as c:
                c.execute('create table incidencias(ms,s,causa)')
                c.executemany("insert into incidencias values(?,?,?)",
                    [(1,'X','ValueError revision tardia del proveedor, cursor retenido'),
                     (2,'X','Sufijo verificado x3 13 ticks a T solo_contexto sha')])
            c.close()
            with patch.object(w,'LAB',Path(root)):
                rows=list(w.market_events(1,2))
            self.assertEqual(rows,[(1,'discrepancia_cotizaciones','X'),(2,'recuperacion_solo_contexto','X · 13 ticks')])
    def test_report_cannot_submit(self):
        import ast
        for module in (w,p):
            src=Path(module.__file__).read_text(encoding='utf-8')
            for node in ast.walk(ast.parse(src)):
                if isinstance(node,ast.Import):
                    self.assertFalse(any(i.name.lower().split('.')[0] in {'metatrader5','servicio','evolution','subprocess'} for i in node.names))
                if isinstance(node,ast.ImportFrom):
                    self.assertNotIn((node.module or '').lower(),['metatrader5','servicio','evolution','subprocess'])
                if isinstance(node,ast.Attribute):
                    self.assertNotIn(node.attr,['order_send','order_check','login'])
if __name__=='__main__':unittest.main()
