"""Comprobación aislada de la contabilidad. Sin terminal, predicciones ni envío."""
import ast
import sys
import unittest
import json, hashlib, sqlite3, tempfile
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'evolution23'))
import local_conversion as cv
import local_watch as w
import local_intervals as li


class Trace(unittest.TestCase):
    def setUp(self):
        self.r=cv.new(300000,'D002','V1','XAUUSD','uid')
        self.r.update(propuesta=True,completada=True,sello_ms=300150)
        self.ev=[{}, {}, {}, {}, {}, [], []]

    def check(self):
        return cv.check_flex(self.r,self.ev,{})

    def test_control_provenance(self):
        self.ev[6].append((299900,'k0_feed'))
        r=self.check()
        self.assertEqual(r['motivo'],'sin_acuse_causa_no_sellada')
        self.assertEqual(r['ultimo_aviso'],'k0_feed')
        self.assertIsNone(r['envio_ms'])

    def test_hold_boundaries(self):
        self.ev[5].append((250000,'wrong_terminal',300000))
        self.assertEqual(self.check()['tipo'],'sin_entrega')
        self.ev[5].append((300000,'wrong_terminal',309000))
        self.assertEqual(self.check()['tipo'],'proteccion_identidad')

    def test_no_receipt_partial(self):
        self.r.update(lote=3)
        self.assertEqual(self.check()['motivo'],'lote_incompleto')

    def test_economic(self):
        self.ev[2]['uid']=(301200,'rejected',dict(why='indices'))
        r=self.check()
        self.assertEqual((r['tipo'],r['admision']),('economico','denegada'))
        self.assertFalse(cv.summarize([r])['enviadas'])

    def test_unknown_is_not_order(self):
        self.ev[3]['uid']=('UNKNOWN',None,{})
        self.assertEqual(self.check()['tipo'],'sin_confirmar')
        self.assertFalse(cv.summarize([self.r])['enviadas'])

    def test_attempt_is_not_fill(self):
        self.ev[1]['uid']=dict(attempt=dict(ms_send=301050,ms_return=301054,request={},code=10009))
        r=self.check()
        self.assertIsNone(r['fill_ms'])
        self.assertEqual(cv.summarize([r])['enviadas'],1)

    def test_ticket_matching(self):
        self.ev[1]['uid']=dict(confirmed_entry=dict(ticket=7,at=301000,price=10,volume=1))
        self.ev[3]['uid']=('CLOSED',7,{})
        self.ev[4]['uid']=(8,319000,-1.5,-.5,[dict(ms=301000),dict(ms=319000)])
        with self.assertRaises(ValueError):self.check()
        self.ev[4]['uid']=(7,319000,-1.5,-.5,[dict(ms=301000),dict(ms=319000)])
        self.assertEqual(self.check()['neto_usd'],-1.5)
        self.assertEqual(cv.summarize([self.r])['cerradas'],1)

    def test_unique(self):
        with self.assertRaises(ValueError):cv.summarize([self.r,self.r])

    def test_same_event(self):
        q=dict(forecast=30,stamp=310,side=1,expert='V1')
        self.assertEqual(cv.pair(30,310,q,dict(q,expert='N1')),'igual')
        self.assertEqual(cv.pair(30,310,q,dict(q,side=0)),'distinta')
        self.assertEqual(cv.pair(30,310,q,dict(q,stamp=315,side=0)),'sin_par')

    def test_partial_valuation(self):
        self.assertEqual(cv.pair_outcome(dict(side=1,id='a'),{'a':(1,1,None,None)})[1],None)
        self.assertEqual(cv.pair_outcome(dict(side=0),{})[1],0)

    def test_native_precheck(self):
        r=cv.main_path(self.r,{'uid':dict(motivo='path_unconfirmed',reserva_ms=310000)})
        self.assertEqual(cv.summarize([r])['enviadas'],0)
        self.assertEqual(r['tipo'],'tecnico')

    def test_abstention(self):
        r=cv.native(300000,2,{}, {('Impulse','US Tech 100',300000):(300345,'no_signal',None)},'D001')
        self.assertFalse(r['propuesta'])
        self.assertEqual(cv.summarize([r])['abstenciones'],1)

    def test_k0_and_qi_distinct(self):
        s={('K0_scan','US Tech 100',900000):(900090,'slot',None),
           ('K0','US Tech 100',900000):(901040,'signal','[1,0,901000,0,0,0,0]'),
           ('Impulse','US Tech 100',900000):(900040,'signal','{"setup":900000,"timestamp":900000,"side":1}')}
        out=[cv.native(900000,i,{},s,'D001') for i in [1,2]]
        self.assertEqual(cv.summarize(out)['propuestas'],2)

    def test_read_only_boundary(self):
        tree=ast.parse(Path(cv.__file__).read_text(encoding='utf-8'))
        names=[n.id for n in ast.walk(tree) if isinstance(n,ast.Name)]
        attrs=[n.attr for n in ast.walk(tree) if isinstance(n,ast.Attribute)]
        self.assertFalse(set(names+attrs)&{'MetaTrader5','order_send','initialize','subprocess','connect','exec','eval'})

    def test_resource_pause(self):
        self.assertEqual(w.classify(dict(fault='reserva de recursos')),'pausa_preventiva')
        self.assertEqual(w.classify(dict(fault='recursos_confirmados')),'recursos')

    def test_interval_cover(self):
        from contextlib import closing
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('create table chunks(lo,hi,sha,stamp)')
            db.execute("insert into chunks values(0,600000,'a',600002)")
            self.assertEqual(li.interval(db,0,600000),li.interval(db,300000,600000))
            for start,stop in [(0,300000),(600000,900000),(1,600000)]:
                with self.assertRaises(ValueError):li.interval(db,start,stop)
            db.execute("insert into chunks values(300000,600000,'b',600002)")
            with self.assertRaises(ValueError):li.interval(db,300000,600000)
            db.execute("insert into chunks values(900000,1200000,'c',1199999)")
            with self.assertRaises(ValueError):li.interval(db,900000,1200000)

    def test_prior_pause_is_context(self):
        from local_performance import annotate
        rows={300000:dict(V1='late',receipt='sin_acuse'),600000:dict(V1='late',receipt='sin_acuse')}
        annotate(rows,[],[],{4:dict(pausa_fuente=True,cause='recursos',at=272000,feed_until=0)})
        self.assertEqual(rows[300000]['causa_V1'],'precedida_pausa_recursos')
        self.assertEqual(rows[600000]['causa_V1'],'tardia_sin_atribuir')

    def test_original_when_current(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            comp=root/'competicion'
            comp.mkdir()
            (root/'results').mkdir()
            (comp/'estado.json').write_text('{"until_utc":"1970-01-01T00:05:00+00:00"}')
            (root/'results/prospective_books.json').write_text('{"orders":false,"terminal":false,"stalled":false,"through":300000}')
            with patch.object(w,'COMP',comp),patch.object(w,'OUT',root),patch.object(li,'COMPAT',root/'tmp'),patch.object(li,'generate') as calc:
                self.assertEqual(li.select(),comp)
                calc.assert_not_called()

    def test_stopped_or_mixed_book(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            comp=root/'competicion'
            comp.mkdir()
            (root/'results').mkdir()
            (comp/'estado.json').write_text('{"until_utc":"1970-01-01T00:05:00+00:00"}')
            (root/'results/prospective_books.json').write_text('{"orders":true,"terminal":false,"stalled":false,"through":600000}')
            with patch.object(w,'COMP',comp),patch.object(w,'OUT',root),patch.object(li,'COMPAT',root/'tmp'),patch.object(li,'generate') as calc:
                self.assertEqual(li.select(),comp)
                self.assertIn('aviso',w.read(root/'origen_comparacion.json'))
                calc.assert_not_called()

    def test_anchors_immutable(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/'quotes').mkdir()
            pkt=root/'quotes/0.npz'
            pkt.write_bytes(b'fixture')
            src=sqlite3.connect(root/'stream.sqlite')
            src.execute('create table chunks(lo,hi,stamp,sha)')
            src.execute('insert into chunks values(0,300000,300050,?)',(hashlib.sha256(pkt.read_bytes()).hexdigest(),))
            src.commit()
            src.close()
            folder=root/'k0_transicion_20261215/memoria'
            folder.mkdir(parents=True)
            c=sqlite3.connect(folder/'recepcion.sqlite')
            c.execute('create table directas(s,ms,b,a,rec)')
            c.executemany("insert into directas values('XAUUSD',?,?,?,?)",
                          [(300999,1,2,301009),(301010,4,5,306000),(301030,7,8,301060)])
            c.commit()
            c.close()
            db=sqlite3.connect(':memory:')
            self.r.update(sha_fuente='chain',modelo='model',commit_ms=300170,lado=-1)
            with patch.object(w,'LAB',root),patch.object(w,'LIVE',root):
                cv.anchor(db,310000,[self.r])
                cv.anchor(db,320000,[self.r])
                self.assertEqual(db.execute('select count(*) from anclas_locales').fetchone()[0],2)
                body=db.execute("select datos from anclas_locales where origen='referencia_K0'").fetchone()[0]
                self.assertEqual(json.loads(body)[4]['ms_bid_ask_rec'],[301030,7,8,301060])
                self.assertIsNone(self.r['fill_ms'])
                pkt.write_bytes(b'changed')
                with self.assertRaises(ValueError):cv.anchor(db,330000,[dict(self.r,id='other')])
            db.close()


if __name__=='__main__':unittest.main()
