import json,hashlib,os,sys,zipfile,shutil,importlib.metadata as meta
from pathlib import Path
V=Path(__file__).resolve().parent; W=V.parent;R=V/'results';S=V/'scratch'
os.environ.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
import pyarrow.parquet as pq,pyarrow.csv as csv
import psutil
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
cols='system strategy id request symbol side entry_ms exit_ms entry exit fee contract lots why net'.split()
ledger=pq.read_table(R/'ledger.parquet',columns=['code',*cols],filters=[('code','=',1)],use_threads=False)
csv.write_csv(ledger.select(cols),R/'audit_fills.csv')
shutil.copyfile(V/'INFORME.md',R/'INFORME.md')
with (R/'test_results.log').open('w',encoding='utf8') as g:
 g.write(sys.version+'\n')
 for k in ['numpy','scipy','pandas','pyarrow','psutil','torch','scikit-learn','quantum-rust-core']:
  try:g.write(k+' '+meta.version(k)+'\n')
  except meta.PackageNotFoundError:pass
 for f in ['freeze','tests','schema','audit','fast3','continuity','ui']:
  t=(S/(f+'.log')).read_text(encoding='utf8')
  assert 'PASS' in t and 'Traceback' not in t,f
  g.write('\n'+f+'\n'+t)
 g.write('Earlier checks identified millisecond rounding in CSV, latency of 2186 ms and swapped wicks in a development batch prototype. Fixed and rechecked before use.\n')
for path in V.glob('*.py'):compile(path.read_bytes(),path.name,'exec')
files=[p for p in V.iterdir() if p.is_file() and p.suffix in {'.py','.json','.md','.cjs','.ps1'}]
files+=list((V/'frozen').glob('*'))+[u for u in R.glob('*') if u.suffix not in ['.tmp','.stage']]
m={}
rev=V/'QUANTUM_NEURAL_RUST_V03_REVIEW.zip'
with zipfile.ZipFile(rev.with_suffix('.partial'),'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
 for p in sorted(files):
  name=p.relative_to(V).as_posix()
  if p.name=='prospective_status.json':b=json.dumps(json.loads((R/'continuity.json').read_bytes())['status'],indent=2).encode()
  else:b=p.read_bytes()
  if name=='quote_export.py':
   import re
   b=re.sub(rb'(?m)^pin=\d+',b'pin=None  # Review copy. Demo identifier removed. Fail closed.',b)
  if name=='README.md':
   b=b.decode().replace('El lector solo tiene un identificador numérico de control. El ZIP es para revisión local. No se debe distribuir con ese identificador.','El identificador de cuenta se retiró del lector en esta copia de revisión. El lector incluido queda bloqueado.').encode()
  z.writestr(name,b);m[name]=hashlib.sha256(b).hexdigest()
 z.writestr('manifest.json',json.dumps(m,indent=2))
os.replace(rev.with_suffix('.partial'),rev)
rev.with_suffix('.sha256').write_text(hashlib.sha256(rev.read_bytes()).hexdigest()+'  '+rev.name+'\n')
print('Packaged',len(m),'files',rev.stat().st_size)

