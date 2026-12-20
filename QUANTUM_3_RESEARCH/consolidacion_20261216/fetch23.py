"""Descarga opcional sin credenciales. Sólo meses públicos fijados. Nunca deserializa código externo."""
import urllib.request as u,datetime,json,hashlib,time,shutil
from pathlib import Path
root=Path(__file__).resolve().parent
cache=root/'externo';cache.mkdir(exist_ok=True)
rev='5b39dfc0a8f0eb7196bf092807aba9a15912d54a'
url='https://huggingface.co/datasets/Henrik404/dukascopy-ticks'
api='https://huggingface.co/api/datasets/Henrik404/dukascopy-ticks/revision/'+rev+'?blobs=true'
def fetch():
 record=root/'results/external_lock23.json'
 h=hashlib.sha256((root/'ampliacion.md').read_bytes()).hexdigest()
 if not record.exists():record.write_text(json.dumps(dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),hash=h,revision=rev)),encoding='utf8')
 assert json.loads(record.read_bytes())['hash']==h
 try:meta=json.load(u.urlopen(api,timeout=24))
 except Exception:meta=json.load(u.urlopen(api.split('/revision')[0]+'?blobs=true',timeout=24))
 assert meta['sha']==rev
 info={v['rfilename']:v for v in meta['siblings']}
 report=[]
 for yr,m in [(2022,i) for i in range(10,13)]+[(2023,i) for i in range(1,13)]:
  for s in ('EURUSD','GBPUSD','XAGUSD'):
   name=f'{s}_{yr}-{m:02d}.parquet';path=cache/name;rel='data/'+s+'/'+name
   ref=info[rel]; target=ref['lfs']['sha256']
   assert ref['size']<80000000 and shutil.disk_usage(cache).free>9*1024**3
   if not path.exists():
    link=url+'/resolve/'+rev+'/'+rel+'?download=true'
    for retry in range(3):
     try:
      data=u.urlopen(link,timeout=35).read(ref['size']+1)
      assert len(data)==ref['size'] and hashlib.sha256(data).hexdigest()==target
      path.write_bytes(data);break
     except Exception as e:
      print(name,type(e).__name__,str(e)[:100],flush=True)
      if retry==2:raise
      time.sleep(4+retry*3)
   assert hashlib.sha256(path.read_bytes()).hexdigest()==target
   report.append(dict(name=name,size=ref['size'],sha=target))
  print(yr,m,len(report),flush=True)
 (root/'results/ext_files23.json').write_text(json.dumps(report,indent=2))
if __name__=='__main__':fetch()
