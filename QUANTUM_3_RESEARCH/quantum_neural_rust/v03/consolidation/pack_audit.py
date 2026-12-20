"""Small archival report. Omits live databases, raw quotes, weights, terminals and account state."""
from pathlib import Path
import hashlib, json, zipfile
P=Path(__file__).resolve().parent
V=P.parent
out=P/'REVISION_CONSOLIDACION.zip'
source=[p for p in P.iterdir() if p.suffix in {'.md','.py','.rs','.json','.ps1'}]+[p for p in (P/'evidence').iterdir() if p.suffix in {'.csv','.json','.log','.parquet'}]+[V/k for k in ['observer03.py','base03.py','competence.py','stream_features.py','protocol.json','book03.py','service.ps1','runtime.json','quote_export.py']]+[P/'pre/observer03.py']
manifest={}
with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
 for p in sorted(source):
  h=p.read_bytes()
  name=p.relative_to(V).as_posix()
  archive.writestr(name,h);manifest[name]=hashlib.sha256(h).hexdigest()
 archive.writestr('MANIFEST.json',json.dumps(manifest,indent=1))
with zipfile.ZipFile(out) as archive:
 assert archive.testzip() is None
 assert all(hashlib.sha256(archive.read(k)).hexdigest()==v for k,v in manifest.items())
key=hashlib.sha256(out.read_bytes()).hexdigest()
out.with_suffix('.sha256').write_text(key+'  '+out.name+'\n')
print(len(manifest),out.stat().st_size,key)
