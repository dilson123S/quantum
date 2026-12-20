from pathlib import Path
import json,hashlib,zipfile,datetime as dt
root=Path(__file__).parent.resolve()
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
keep=sorted(p for p in root.rglob('*') if p.is_file() and 'cache' not in p.parts and '__pycache__' not in p.parts and 'runtime' not in p.parts and p.name not in ('manifest.json','output.log','errors.log') and p.suffix in ['.md','.txt','.py','.json','.html','.csv','.log'])
d=dict(utc=dt.datetime.now(dt.timezone.utc).isoformat(),scope='V0.2. Evaluación histórica. Sin datos prospectivos en la muestra.',files={p.relative_to(root).as_posix():sha(p) for p in keep})
manifest=root/'manifest.json'
manifest.write_text(json.dumps(d,ensure_ascii=False,indent=2),'utf8')
name=root/'QUANTUM_INTRADAY_V02_REVIEW.zip'
with zipfile.ZipFile(name,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
 for p in keep+[manifest]:z.write(p,p.relative_to(root).as_posix())
name.with_suffix('.zip.sha256').write_text(sha(name)+'  '+name.name+'\n','utf8')
print(len(keep),name.stat().st_size,sha(name))
