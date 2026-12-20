from pathlib import Path
import json,sys,hashlib,time
P=Path(__file__).resolve().parents[1];L=P.parent;J=L/'quantum_neural_rust';V=J/'v03';X=L/'Quantum_Experimental';Q=L.parent/'quantum'
for d in ('results','configs','rust/src','rust/benches','rust/tests','tests','scratch'):(P/d).mkdir(exist_ok=True,parents=True)
def hashfile(f):
 try:
  with f.open('rb') as r:return hashlib.file_digest(r,'sha256').hexdigest()
 except PermissionError:print(f);raise
def originals():
 files=set()
 for root in [Q/'evolution',Q/'evolution25',L/'evolution',L/'k0_transicion_20261215',L/'quantum_intraday_v02',L/'consolidacion_20261216',L/'inicializacion_demo_20261216',J/'nanojev',J/'rust_core/src',J/'research',V,J/'v02/models',X,L/'NanoJev_V2_20261217']:
  for p in root.rglob('*'):
   if p.suffix=='.lock' and p.name!='Cargo.lock':continue
   if p.suffix.lower() not in ('.rs','.py','.ps1','.toml','.lock','.pt','.pth','.npz','.safetensors','.onnx','.json','.exe','.yaml'):continue
   if any(n in p.relative_to(root).parts[:-1] for n in ['run','live','results','scratch','prospective','target','cache','tape','quotes','vivo','snapshots','ticks','__pycache__','data','evidence','logs','backups']):continue
   if p.name in ('status.json','estado.json','books.json','runtime.json','health.json','last.json','feed.json'):continue
   if p.is_file() and p.stat().st_size<100*2**20:files.add(p)
 for f in (J/'results').glob('*calibrat*.json'):files.add(f)
 return sorted(files)
if __name__=='__main__':
 out=P/'configs/originals.json'
 if out.exists():
  a=json.loads(out.read_bytes());diff=[k for k,h in a['sha256'].items() if not (L.parent/k).is_file() or hashfile(L.parent/k)!=h]
  print('checked',len(a['sha256']),'changed',diff[:20]);assert not diff
 else:
  start=time.time_ns()//1000000; hashes={f.relative_to(L.parent).as_posix():hashfile(f) for f in originals()}
  with out.open('x') as w:json.dump(dict(start=start,end=time.time_ns()//1000000,sha256=hashes),w,indent=1)
  print(len(hashes),hashfile(out))
