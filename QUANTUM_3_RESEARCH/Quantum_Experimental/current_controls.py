"""Repite solo los controles de coste y presupuesto del protocolo para el paquete actual."""
from pathlib import Path
import shutil,subprocess,tempfile,sys,os,json,hashlib
assert sys.flags.isolated and sys.dont_write_bytecode and __debug__
L=Path(__file__).resolve().parent
C=L/'cache'
T=L.parent/'Quantum_Unrestricted_Lab'/'cache'
if (C/'local').exists():T=C
bin=L/('experimental.exe' if os.name=='nt' else 'experimental')
seal=json.loads((L/'seal.json').read_bytes())
assert not (L/'STOP').exists() and hashlib.sha256(bin.read_bytes()).hexdigest()==seal['hashes']['experimental.exe']
days=[x for x in (C/'days.txt').read_text().splitlines() if int(x)*86400000>=1782864000000]
assert len(days)==43
with tempfile.TemporaryDirectory(dir=L) as tmp:
 root=Path(tmp);a=root/'cache';a.mkdir()
 (a/'local').touch()
 shutil.copyfile(L/'contracts.json',root/'contracts.json')
 (a/'days.txt').write_text('\n'.join(days)+'\n')
 (a/'jobs.txt').write_text('\n'.join(r for r in (C/'jobs.txt').read_text().splitlines() if int(r.split(',')[3])>=1782864000000)+'\n')
 for d in days:shutil.copyfile(T/(d+'.bin'),a/(d+'.bin'))
 for scenario in ('cap','mix'):
  assert not (L/'STOP').exists()
  subprocess.run([str(bin),scenario],cwd=root,check=True)
  for what in ('audit','days'):
   f=a/(scenario+'_'+what+'.csv');shutil.copyfile(f,C/('current_'+f.name))

