"""Ejecutar en una copia descomprimida, nunca en la instalación activa. Comprueba el recorte sin tocar originales."""
from pathlib import Path
import sys,os,tempfile,shutil,subprocess,hashlib
L=Path(__file__).resolve().parent
assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
assert not (L/'prospective/guard.lock').exists() and not (L/'STOP').exists()
c=L/'cache';assert (c/'local').exists()
def sha(f):
 with f.open('rb') as file:return hashlib.file_digest(file,'sha256').hexdigest()
with tempfile.TemporaryDirectory(dir=L) as tmp:
 root=Path(tmp);a=root/'cache';a.mkdir();(a/'local').touch()
 shutil.copyfile(L/'contracts.json',root/'contracts.json')
 days=[v for v in (c/'days.txt').read_text().splitlines() if int(v)*86400000>=1782864000000]
 assert len(days)==43
 for d in days:shutil.copyfile(c/(d+'.bin'),a/(d+'.bin'))
 (a/'days.txt').write_text('\n'.join(days)+'\n')
 (a/'jobs.txt').write_text('\n'.join(r for r in (c/'jobs.txt').read_text().splitlines() if int(r.split(',')[3])>=1782864000000)+'\n')
 for k in ('mix','cap'):
  subprocess.run([str(L/('experimental.exe' if os.name=='nt' else 'experimental')),k],cwd=root,check=True)
  for f in ('audit','days'):
   name=f'{k}_{f}.csv'
   assert sha(a/name)==sha(c/('current_'+name)),name
 print('Controles del paquete 1 reproducidos')

