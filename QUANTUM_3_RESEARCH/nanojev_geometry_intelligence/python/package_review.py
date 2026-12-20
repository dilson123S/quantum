import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
C=pl.col
import zipfile
def process():
 room()
 assert not load(O/'gate.json')['authorise_head']
 for f in ['geometry_training_metrics.csv','geometry_calibration.csv']:assert not (O/f).exists()
 logs=[]
 for name in ['cargo','independent','portable','browser','integrity']:
  b=(P/f'tests/{name}.log').read_bytes()
  s=b.decode('utf-16' if b[:2]==b'\xff\xfe' else 'utf-8-sig')
  assert s and 'FAILED' not in s and 'Traceback' not in s
  logs.append('=== '+name+' ===\n'+s)
 assert 'VERIFIED' in logs[1]
 (O/'test_results.log').write_text('\n'.join(logs),encoding='utf8')
 (P/'INFORME.md').write_bytes((O/'INFORME.md').read_bytes())
 paths=[]
 for src in ['configs','tests','rust','python','web','results']:
  for f in sorted((P/src).rglob('*')):
   if 'target' in f.parts or '__pycache__' in f.parts or not f.is_file():continue
   assert f.suffix not in ('.sqlite','.key','.exe','.db','.pkl','.pt','.npz')
   paths.append(f)
 paths.extend([P/'INFORME.md',P/'README.md',P/'REPRODUCIR.ps1'])
 hashes={f.relative_to(P).as_posix():hashfile(f) for f in paths}
 digest=P/'SHA256.json';dump(digest,hashes)
 paths.append(digest)
 dst=P/'NANOJEV_GEOMETRY_V1_REVIEW.zip'
 tmp=dst.with_suffix('.partial')
 with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
  for i,f in enumerate(paths):
   if i%18==0:room()
   z.write(f,f.relative_to(P).as_posix())
 with zipfile.ZipFile(tmp) as z:
  assert len(z.namelist())==len(paths)
  assert json.loads(z.read('SHA256.json'))==hashes
  for n,h in hashes.items():
   with z.open(n) as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==h,n
 tmp.replace(dst)
 checksum=hashfile(dst)
 dst.with_suffix('.zip.sha256').write_text(checksum+'  '+dst.name+'\n',encoding='ascii')
 print('ZIP verified',len(paths),dst.stat().st_size,checksum)
if __name__=='__main__':process()
