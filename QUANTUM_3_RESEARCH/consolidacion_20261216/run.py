"""Reproducción aislada de decisiones. Ejecutar python -I -B run.py <acción>."""
import sys,os,hashlib,json,datetime as dt
from pathlib import Path
W=Path(__file__).resolve().parent
O=W/'results'; V=W.parent/'quantum_intraday_v02'; K=W.parent/'portabilidad_tanda1_20261215'; N=W.parent/'portabilidad_tanda2_20261215'
assert sys.flags.isolated and sys.dont_write_bytecode and __debug__
def guard(k,a):
 if k.startswith(('socket.connect','socket.bind','sqlite3.connect','subprocess.Popen','os.system','os.startfile','os.exec','os.spawn')):raise PermissionError(k)
 if k=='import' and a[0].split('.')[0].lower() in ('metatrader5','evolution','captura','lector','win32com'):raise PermissionError(k)
 if k=='open' and isinstance(a[0],str):
  p=os.path.normcase(os.path.abspath(a[0]))
  if any(word in p for word in ('\\observer\\','k0_transicion','k0_lab_paralelo','\\evolution\\','\\reservas\\','\\prospectivo\\')):raise PermissionError('reservas')
  if a[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC) and not p.startswith(os.path.normcase(str(W))+os.sep) and a[0]!=os.devnull:raise PermissionError('escritura')
sys.addaudithook(guard)
sys.path[:0]=[str(W),str(V)]
from base import *
from parity import compare
from data.contract_adapter import contracts,monetary,margin
def csv(x,f):
 pd.DataFrame(x).to_csv(O/(f+'.csv'),index=False)
def read(f):return json.loads(f.read_bytes())
def panel0(s):return pd.read_csv(C/(s+'.csv.gz'),float_precision='round_trip')
def lock():
 room()
 assert sha(OLD/'manifest.json')=='20121facd6a6d7117ed1f3e377a640856c183934f150803e6588abf270481100'
 assert sha(V/'manifest.json')=='76806e50e1e325cfec4d565622f3374a6b6b3dd34d8b7ba1e9a17b6b9b700725'
 assert sha(K/'huellas.json')=='98b673357676f03b25d47a9f53032f71a2d86738d3ab6a16fd94db1355531f21'
 for rel,h in read(V/'manifest.json')['files'].items():
  if (rel.endswith('.py') and not rel.startswith('observer/')) or rel in ('results/parity.json','config/protocolo.json','preregistro.json'):assert sha(V/rel)==h,rel
 for rel,h in read(K/'huellas.json').items():
  if rel.endswith('.py') or rel in ('k0_original.csv','deteccion_original.csv','equivalencia.csv'):assert sha(K/rel)==h,rel
 for s in [*TARGET,'XAUUSD']:
  fn=s+'.csv.gz'
  assert sha(C/fn)==read(R/'parity.json')['cache'][fn]
 fs=[OLD/'manifest.json',V/'manifest.json',K/'huellas.json',K/'k0_original.csv',N/'nasdaq_congelada.csv',*sorted((W/'config').glob('*'))]
 stamps={str(x.relative_to(W.parent)):sha(x) for x in fs}
 if not (W/'preregistro.json').exists():dump(W/'preregistro.json',dict(utc=now(),hashes=stamps))
 assert read(W/'preregistro.json')['hashes']==stamps
 return sha(W/'preregistro.json')
def ledger():
 return pd.read_csv(K/'k0_original.csv',float_precision='round_trip').query("modo=='base'").copy()
def subset(f):
 d=src(f)
 return d[d.instrument.isin(TARGET)&d.period.isin(['A','B'])]
def repro():
 h=lock();verify_old(True);csv(contracts(),'contracts')
 k=ledger()
 frozen=pd.read_csv(N/'nasdaq_congelada.csv',float_precision='round_trip').query("modo=='base'")
 pd.testing.assert_frame_equal(k[k.symbol=='US Tech 100'].reset_index(drop=True),frozen.reset_index(drop=True),check_dtype=False,atol=1e-10,rtol=1e-10)
 print('K0 base',k.groupby('symbol').agg({'toma':'sum','neto_R':'sum'}))
 opp,sig,t,r=map(subset,['opportunities','signals','trades','rejected_trades'])
 tr=old('transitions');proof=[]
 for s in TARGET:
  x=panel0(s)
  events=[v for v in stream(x.itertuples(index=False),'IMPULSE','base') if v['period'] in ('A','B')]
  requests=[v for v in events if v['state']=='ENTRY_REQUESTED']
  for v in requests:
   v['census']=admit(v,tape(s,v['day']))['reason'] or 'eligible';v['paired']=None
  compare(events,opp[opp.instrument==s],['opportunity_id'])
  compare(requests,sig[sig.instrument==s],['opportunity_id'])
  tx,rej,trans,_=run_rows(requests)
  compare(tx,t[t.instrument==s],['opportunity_id','scenario'])
  compare(rej,r[r.instrument==s],['opportunity_id','scenario'])
  compare(trans,tr[tr.opportunity_id.isin(sig[sig.instrument==s].opportunity_id)],['opportunity_id','scenario','transition'])
  z=t[(t.instrument==s)&(t.scenario=='base')]
  proof.append(dict(symbol=s,events=len(events),requests=len(requests),trades=len(z),net_r=z.net_r.sum(),transitions=len(trans),differences=0))
  print(proof[-1])
 assert sum(v['trades'] for v in proof)==100
 for f,d in zip(['opportunities','signals','trades','rejected'],[opp,sig,t,r]):
  if 'scenario' in d:d=d[d.scenario=='base']
  d.to_csv(W/'cache'/(f+'.csv'),index=False)
 dump(O/'parity.json',dict(utc=now(),lock=h,proof=proof,cache={x.name:sha(x) for x in (W/'cache').glob('*.csv')}))
def gate():
 info=read(O/'parity.json')
 assert lock()==info['lock'] and sum(v['trades'] for v in info['proof'])==100
 for rel,h in info['cache'].items():assert sha(W/'cache'/rel)==h
if __name__=='__main__':
 action=sys.argv[1];sys.modules['run']=sys.modules['__main__']
 if action=='parity':repro()
 else:
  gate();__import__(action).run()
