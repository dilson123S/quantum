import sys,zipfile,os,json,hashlib,shutil
from pathlib import Path
L=Path(__file__).resolve().parent;T=L.parent/'Quantum_Unrestricted_Lab/cache'
assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
assert not (L/'STOP').exists() and shutil.disk_usage(L).free>6*2**30
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
dest=L/'Quantum_Experimental_REVISION.zip';tmp=dest.with_suffix('.zip.tmp')
files={p.relative_to(L).as_posix():p for p in L.iterdir() if p.is_file() and p.suffix in ('.py','.md','.rs','.html','.json','.ps1') and p.name not in ('check_source.py',)}
for folder in ('cache','results'):
 for p in (L/folder).iterdir():
  if p.is_file() and p.suffix in ('.txt','.csv','.json','.md','.html'):files[p.relative_to(L).as_posix()]=p
files['prospective/freeze.json']=L/'prospective/freeze.json'
files['cache/manifest.json']=T/'manifest.json'
for time in json.loads((T/'manifest.json').read_bytes())['days']:files[f'cache/{time}.bin']=T/f'{time}.bin'
for name,dig in json.loads((L/'prospective/freeze.json').read_bytes())['files'].items():assert sha(L/name)==dig,name
digest={}
with zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=2) as z:
 for k,p in sorted(files.items()):
  assert p.resolve().is_relative_to(L) or p.resolve().is_relative_to(T)
  b=p.read_bytes()
  z.writestr(k,b);digest[k]=hashlib.sha256(b).hexdigest()
 z.writestr('cache/local',b'');digest['cache/local']=hashlib.sha256(b'').hexdigest()
 z.writestr('SHA256.txt',''.join(f'{h}  {k}\n' for k,h in digest.items()))
with zipfile.ZipFile(tmp) as z:
 assert z.testzip()==None and len(z.namelist())==len(digest)+1
 for k,h in digest.items():
  with z.open(k) as inp:assert hashlib.file_digest(inp,'sha256').hexdigest()==h,k
tmp.replace(dest)
h=sha(dest);dest.with_suffix('.zip.sha256').write_text(h+'  '+dest.name+'\n')
print(len(files)+2,dest.stat().st_size,h)


