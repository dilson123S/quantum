"""Comprobaciones reproducibles, incluidas las de la evidencia sellada. Nunca envía."""
import sys,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
import archive, observe, compare, economic
class Integrity(unittest.TestCase):
 def test_frozen_model(self):
  pins()
  a=archive.rows(OUT/'features.csv')
  self.assertEqual(len(a),403)
  self.assertEqual(max(float(r['error']) for r in a),0)
  self.assertEqual(len({(x['t'],x['j']) for x in a}),len(a))
  self.assertEqual(len(archive.rows(P/'instrument_dependencies.csv')),4*(55+27))
 def test_no_gold_h1(self):
  a=archive.rows(OUT/'no_gold_h1.csv')
  self.assertEqual(len(a),54)
  self.assertTrue(all(x['change_side']=='False' and float(x['impact_no_h1_gold'])<1e-6 for x in a))
 def test_cross_dependency(self):
  a=[r for r in archive.rows(OUT/'sensitivity.csv') if r['j']=='1' and r['peer']=='0']
  self.assertEqual(len(a),18)
  self.assertTrue(all(float(r['abs_delta'])>0 for r in a))
 def test_evidence(self):
  for key in ['provenance','replay']:archive.verify_chain(OUT/key)
  q=archive.rows(OUT/'quotes_2215.csv')
  self.assertEqual([x['presente_nano'] for x in q],['0']*649+['1']*178)
  self.assertEqual([int(x['ms']) for x in q],sorted(int(x['ms']) for x in q))
 def test_tamper_and_replay(self):
  with tempfile.TemporaryDirectory(dir=OUT) as td:
   p=Path(td);archive.chain(p,[{'seq':1},{'seq':2}]);archive.verify_chain(p)
   self.assertRaises(ValueError,archive.chain,p,[{'seq':1},{'seq':1}])
   (p/'0001.json').write_bytes((p/'0000.json').read_bytes())
   self.assertRaises(ValueError,archive.verify_chain,p)
 def test_nonconsecutive_is_not_old_context(self):
  t=30*STEP
  def bar(tm):return [0,tm,1,2,1,2,0,0,0,1]
  f={(j,k):[bar(t-STEP)]*73+[bar(t)] for j in range(4) for k in TF}
  f[0,5][-2]=bar(t-STEP*2)
  self.assertEqual(proof(f,1,t)[1][0],'missing_mask')
  f[0,5][-2]=bar(t-STEP);f[0,5][-2][-1]=0
  self.assertRaises(ValueError,proof,f,1,t)
  f[1,5][-1]=bar(t+1)
  self.assertRaises(ValueError,proof,f,1,t)
 def test_protocol_complete_and_partial(self):
  a=archive.rows(OUT/'transport.csv')
  self.assertEqual(len(a),416)
  self.assertEqual(sum(r['A']=='1' for r in a),360)
  self.assertEqual(sum(r['B']=='1' for r in a),398)
  self.assertEqual([r['side'] for r in a if r['reason']=='batch_only'],['0']*39)
  self.assertEqual([r['ref'] for r in a if r['A']=='1' and r['B']=='0'],['N|17975643000000|-1'])
  t={r['t'] for r in a if r['reason']!='common' or 'missing_mask' in r['dependencies']}
  self.assertTrue(all(r['A']==r['B'] for r in a if r['t'] not in t))
 def test_atomic_receiver_boundary(self):
  t=1797612000000
  with ro() as db:
   rows=db.execute(SQL+' and f.t=? order by f.j',(t,)).fetchall()
   chunk=db.execute('select * from chunks where hi=?',(t,)).fetchone()
   fr=tables(db,t)
  def check(mode,rs,lag=999):
   return observe.evaluate(mode,rs,fr,t,rows[0][6],chunk,True,lambda:t+lag)['accepted']
  self.assertEqual(check('A',rows),[0,1,2,3])
  self.assertEqual(check('A',rows[1:]),[])
  self.assertEqual(check('B',rows[1:]),[1,2,3])
  self.assertEqual(check('B',rows+[rows[0]]),[1,2,3])
  self.assertEqual(check('B',rows,1000),[])
  self.assertEqual(check('B',rows,5),[])
  broken=list(rows[0]);broken[5]='wrong_weights'
  self.assertEqual(check('B',[broken]+rows[1:]),[1,2,3])
  self.assertEqual(check('A',[broken]+rows[1:]),[])
 def test_benchmark(self):
  meta=load(OUT/'last_bench.json')
  self.assertEqual(filehash(OUT/'packets.bin'),meta['source'])
  for r in archive.rows(P/'runtime_benchmark.csv'):
   self.assertEqual(filehash(OUT/meta['folder']/(r['runtime']+'.csv')),r['source'])
   self.assertEqual(int(r['lost']),0)
   if r['symbol']=='batch':
    self.assertEqual((float(r['A_mean']),float(r['B_mean'])),(360.,398.))
 def test_faults(self):
  rows=archive.rows(P/'failure_isolation.csv')
  self.assertEqual(len({r['case'] for r in rows}),20)
  for r in rows:
   self.assertEqual(r['result'],'ok')
   self.assertEqual(r['gold']=='true',r['scope']=='background')
   for sym in ('nasdaq','sp500','dow'):self.assertEqual(r[sym]=='true',r['scope'] in ('local','background'))
 def test_books(self):
  folder=OUT/'portfolio/archive'
  a=load(folder/'results.json')
  self.assertEqual(a['reference']['proposed'],13)
  self.assertAlmostEqual(a['A']['net'],-50.607)
  self.assertAlmostEqual(a['B']['net'],-73.407)
  self.assertEqual(a['A']['unsettled'],1)
  self.assertEqual(a['B']['unsettled'],1)
  self.assertEqual(filehash(folder/'common_A/prospective/forward_audit.csv'),filehash(folder/'common_B/prospective/forward_audit.csv'))
  for arm in 'AB':
   rows=economic.flex(folder/arm/'prospective/forward_audit.csv')
   for r in rows.values():
    if r['reason']!='accepted':continue
    self.assertLessEqual(float(r['risk']),float(r['requested'])+1e-7)
    self.assertLessEqual(float(r['risk']),float(r['available'])+1e-7)
    self.assertLessEqual(len(r['open_ids'].split('|')) if r['open_ids'] else 0,1)
    if int(r['outcome'])<=0:self.assertTrue(math.isnan(float(r['net'])))
 def test_prospective(self):
  a=compare.records()
  self.assertEqual(len(a),8)
  self.assertTrue(all(x['A']==x['B']=='1' and not x['can_send'] for x in a))
  self.assertEqual(sum(int(x['side'])!=0 for x in a),5)
  self.assertEqual(len({r['ref'] for r in a}),8)
  self.assertTrue(all(0<int(x['A_persist_ms'])<1000 and 0<int(x['B_persist_ms'])<1000 for x in a))
 def test_external_receipts_separate(self):
  receipt=load(OUT/'prospective/receiptsD002.json')
  self.assertEqual(receipt['previous']['net'],-24.98)
  self.assertEqual(len(receipt['events']),8)
  self.assertEqual(sum(r['status'].startswith('rejected') for r in receipt['events'].values()),5)
  self.assertTrue(all(r['status']!='broker_response' for r in receipt['events'].values()))
 def test_causal_handover(self):
  archive.verify_chain(OUT/'terminals')
  m=archive.rows(P/'prospective_comparison.csv')
  self.assertEqual(sum(int(x['common_proposal']) for x in m),5)
  self.assertEqual(sum(int(x['additional_proposal']) for x in m),0)
  for s in 'AB':
   self.assertEqual([x[s+'_economic'] for x in m].count('indices'),2)
   self.assertEqual([x[s+'_economic'] for x in m].count('slots'),1)
   live=[x for x in m if x[s+'_economic']=='accepted']
   self.assertEqual(len(live),2)
   self.assertTrue(all(int(x[s+'_outcome'])<0 and not x[s+'_net'] for x in live))
   self.assertLessEqual(sum(float(x[s+'_risk']) for x in live),25)
   self.assertEqual([float(x[s+'_lots']) for x in live],([.4,.4] if s=='A' else [.3,.9]))
  p=load(OUT/'portfolio/followup/results.json')
  self.assertEqual(p['reference']['proposed'],18)
  self.assertAlmostEqual(p['A']['net']-p['B']['net'],22.8)
  self.assertEqual(p['A']['unsettled'],p['B']['unsettled'])
  self.assertEqual(p['A']['unsettled'],2)
if __name__=='__main__':
 pause();unittest.main(verbosity=2)
