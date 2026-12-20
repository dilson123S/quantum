import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
import zipfile
dest=Path('QUANTUM_RUNTIME_V02_REVIEW.zip')
files=[x for x in P.iterdir() if x.is_file() and x.name not in ('SHA256.json','ZIP.sha256') and x.suffix in ('.py','.md','.log','.rs','.csv','.json','.parquet','.ps1','.html','.cjs')]
files+=list((P/'execution_risk_engine').glob('*.py'))
manifest={p.relative_to(P).as_posix():sha(p) for p in sorted(files)}
dump('SHA256.json',manifest)
with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED,compresslevel=5) as z:
 for name in [*manifest,'SHA256.json']:z.write(P/name,name)
with zipfile.ZipFile(dest) as z:
 assert z.testzip() is None
 for name,h in manifest.items():assert hashlib.sha256(z.read(name)).hexdigest()==h
Path('ZIP.sha256').write_text(sha(dest)+'  '+dest.name+'\n')
print(len(manifest),dest.stat().st_size,sha(dest))
