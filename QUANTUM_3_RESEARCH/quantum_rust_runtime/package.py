from pathlib import Path
import csv,hashlib,zipfile,json,sys
P=Path(__file__).resolve().parent
meta=json.loads((P/'evidence/last_bench.json').read_bytes())
def chosen(q):
 if not q.is_file():return False
 sub=q.relative_to(P)
 if any(x in sub.parts for x in ('target','__pycache__','corte_parcial_1145','.git')):return False
 if any(x.startswith('bench-') and x!=meta['folder'] for x in sub.parts):return False
 return q.name not in ('SHA256.csv','cargo_tests.log') and q.suffix not in ('.pid','.zip','.tmp','.part')
files=sorted(f for f in P.rglob('*') if chosen(f))
manifest=P/'SHA256.csv'
with manifest.open('w',encoding='utf8',newline='') as f:
 w=csv.writer(f);w.writerow(['file','sha256','bytes'])
 for file in files:w.writerow([file.relative_to(P).as_posix(),hashlib.sha256(file.read_bytes()).hexdigest(),file.stat().st_size])
path=P/'QUANTUM_RUST_RUNTIME_V01_REVISION.zip'
with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
 for file in files+[manifest]:z.write(file,'quantum_rust_runtime/'+file.relative_to(P).as_posix())
with zipfile.ZipFile(path) as z:
 assert z.testzip() is None
 for file in files:
  assert z.read('quantum_rust_runtime/'+file.relative_to(P).as_posix())==file.read_bytes()
print(len(files),path.stat().st_size,hashlib.sha256(path.read_bytes()).hexdigest())
