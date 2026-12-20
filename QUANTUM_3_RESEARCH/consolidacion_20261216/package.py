"""Empaqueta sólo las fuentes y los resultados del estudio, sin datos crudos."""
import json,zipfile,hashlib,re,tempfile,subprocess,sys
from pathlib import Path
root=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 files=[p for p in root.iterdir() if p.suffix in ['.py','.md','.html','.in','.cjs'] or p.name=='preregistro.json']
 files+=list((root/'config').glob('*'))+list((root/'results').glob('*'))+list((root/'cache').glob('*.csv'))
 for name in ['README.md','INFORME.md']:
  for f in re.findall(r'\]\(([^)]+)\)',(root/name).read_text('utf8')):
   assert f.startswith('https://') or (root/f).is_file(),f
 assert 'TODO OK' in (root/'results/test_results.log').read_text('utf8')
 assert 'OK 390' in (root/'results/ui.log').read_text('utf8')
 d={p.relative_to(root).as_posix():sha(p) for p in sorted(files)}
 path=root/'SHA256.json';path.write_text(json.dumps(d,indent=2,ensure_ascii=False),'utf8')
 out=root/'QUANTUM_CONSOLIDACION_REVISION.zip'
 with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=7) as z:
  for f in sorted(files+[path]):z.write(f,f.relative_to(root).as_posix())
 with zipfile.ZipFile(out) as z,tempfile.TemporaryDirectory(dir=root/'cache') as tmp:
  assert z.testzip() is None
  z.extractall(tmp)
  subprocess.run([sys.executable,'-I','-B','-X','utf8','verify.py'],cwd=tmp,check=True)
 out.with_suffix('.zip.sha256').write_text(sha(out)+'  '+out.name+'\n','ascii')
 print(out.name,out.stat().st_size,sha(out))
if __name__=='__main__':main()
