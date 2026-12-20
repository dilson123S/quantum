"""Reproduce el cálculo en un directorio temporal usando únicamente la entrega y Rust."""
import sys,csv,hashlib,json,subprocess,tempfile,shutil
from pathlib import Path
P=Path(__file__).resolve().parent
OUT=P/'evidence'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):
 with p.open(encoding='utf8') as f:return list(csv.DictReader(f))
def require(b): 
 if not b: raise ValueError('evidence divergence')
if __name__=='__main__':
 meta=json.loads((OUT/'last_bench.json').read_bytes())
 require(meta['source']==digest(OUT/'packets.bin'))
 require(digest(P/'vendor/experimental.rs')=='d0ff0c7e94f78a0e4f98784dd62a22a1c68e17852d9c6246305c4924649a8b7d')
 with tempfile.TemporaryDirectory() as ts:
  tmp=Path(ts)
  subprocess.run([P/'target/release/quantum_rust_runtime.exe',OUT/'packets.bin',tmp/'output.csv','1'],check=True)
  rows=read(tmp/'output.csv');ref=read(OUT/'transport.csv')
  require(len(rows)==len(ref)==416)
  for a,b in zip(rows,ref):
   require([a[x] for x in ('t','j','ok_a','ok_b')]==[b[x] for x in ('t','j','A','B')])
  print('Recepciones A y B coincidentes',len(rows))
  for run in sorted((OUT/'portfolio').iterdir()):
   for k in ('A','B','common_A','common_B','reference'):
    fp=run/k;work=tmp/run.name/k
    shutil.copytree(fp/'prospective/input',work/'prospective/input')
    shutil.copyfile(fp/'contracts.json',work/'contracts.json')
    subprocess.run([P/'target/release/portfolio.exe','forward'],cwd=work,check=True,capture_output=True)
    for f in ('forward_audit.csv','forward_days.csv'):
     require(digest(fp/'prospective'/f)==digest(work/'prospective'/f))
    print(run.name,k,'ledger + days OK')
  for fp in (OUT/'prospective').glob('*.seal'):
   require(json.loads(fp.read_bytes())['sha']==digest(fp.with_suffix('.json')))
  print('Integridad de los registros pasivos OK')
