"""Empaqueta la revisión local. No incluye cintas, memorias ni credenciales."""
from common import *
import zipfile,importlib.metadata as meta
from audit_review import audit
def pack():
 room();locked()
 files=[p for p in ROOT.iterdir() if p.suffix in ('.py','.txt','.md') or p.name=='preregistro.json']
 for sub in ['config','features','simulation','validation','data','strategies','reports','tests','results']:
  files.extend(f for f in (ROOT/sub).iterdir() if f.is_file() and f.suffix in ('.txt','.md','.yaml','.py','.json','.csv','.log','.png','.html'))
 hashes={p.relative_to(ROOT).as_posix():hashfile(p) for p in sorted(files)}
 refs=[Q5/'Q5_INSTRUMENT_INVENTORY.json',Q5/'parity_extra.json',Q5.parent/'quantum_q7/cost_observations.json',ROOT.parent/'entry_rebuild_02/raw/contracts.json',INV/'procedencia.csv',INV/'especificaciones_publicas.csv',INV/'huellas.json']+[Q5/'market'/s/'used_coverage.csv' for s in I]
 sim=read(OUT/'sim_lock.json')
 require(all(hashes[f]==h for f,h in sim['hashes'].items() if not f.endswith('portfolio_engine.py')),'simulación distinta')
 c=read(OUT/'census_lock.json')
 require(all(hashes['results/'+k]==v for k,v in c['files'].items()),'cambio censo')
 require(read(ROOT/'preregistro.json')['utc']<c['utc']<sim['utc'],'secuencia')
 write(ROOT/'manifest.json',dict(name=E['title'],scope='histórico no prospectivo',packaged=utc(),preregistered=read(ROOT/'preregistro.json')['utc'],census=c['utc'],simulation=sim['utc'],
  precision='tick=0.01 USD de cotización, timestamps UTC milisegundos',seed=4711,replicas=10000,test_count=39,
  python=sys.version,dependencies={k:meta.version(k) for k in ['pandas','numpy','tzdata','playwright']},
  source_sha256={p.relative_to(ROOT.parent.parent).as_posix():hashfile(p) for p in refs},quote_hashes='results/data_quality.csv',
  notes=['Lectura CSV de controles numéricos corregida antes del primer resultado completo','simulation/portfolio_engine.py fue completado en etapa 7, sin cambios a la resolución de ticks.','Sin cartera admisible ni modelos entrenados.'],sha256=hashes))
 audit()
 target=ROOT/'QUANTUM_INTRADAY_REVIEW.zip'
 with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=5) as z:
  for name in ['manifest.json',*hashes]:z.write(ROOT/name,'quantum_intraday_lab/'+name)
 with zipfile.ZipFile(target) as z:
  require(z.testzip()==None,'crc')
  for file,h in hashes.items():require(hashlib.sha256(z.read('quantum_intraday_lab/'+file)).hexdigest()==h,'hash zip')
 h=hashfile(target)
 (ROOT/(target.name+'.sha256')).write_text(h+'  '+target.name+'\n','utf8')
 print('ZIP',target.stat().st_size,h)
if __name__=='__main__':pack()
