from concurrent.futures import ThreadPoolExecutor
import json,urllib.request as u,hashlib,time,shutil,datetime
from pathlib import Path
R=Path(__file__).resolve().parent
ids={'ustech':'30996ad5b0b9e14df51737c3e024374d90b66615','us500':'fd4bdc3e0e68029557b6666831264a0f8390f6b5'}
cache=R/'externo';cache.mkdir(exist_ok=True)
def obtain(row):
 f=cache/row['name']
 if not f.exists():
  for i in range(4):
   try:
    with u.urlopen(row['url'],timeout=48) as x:data=x.read(row['size']+1)
    assert len(data)==row['size'] and hashlib.sha256(data).hexdigest()==row['sha']
    f.write_bytes(data)
    break
   except Exception as e:
    print(row['name'],repr(e)[:70],flush=True)
    if i==3:raise
    time.sleep(5*(i+1))
 assert hashlib.sha256(f.read_bytes()).hexdigest()==row['sha']
def run():
 lock=R/'results/indices_lock.json'
 h=hashlib.sha256((R/'indices.md').read_bytes()).hexdigest()
 if not lock.exists():lock.write_text(json.dumps(dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),hash=h)))
 assert json.loads(lock.read_bytes())['hash']==h
 records=[]
 for s,rev in ids.items():
  j=json.load(u.urlopen('https://huggingface.co/api/datasets/CarlosSilva1/'+s+'-ticks?blobs=true',timeout=30));assert j['sha']==rev
  for v in j['siblings']:
   k=v['rfilename']
   if not k.endswith('.parquet'):continue
   y=int(k[5:9]);m=int(k[16:18])
   if not 202210<=y*100+m<=202412:continue
   assert Path(k).name.startswith(s.upper()+f'-{y}-{m:02d}')
   records.append(dict(symbol=s,year=y,month=m,name=Path(k).name,sha=v['lfs']['sha256'],size=v['size'],url='https://huggingface.co/datasets/CarlosSilva1/'+s+'-ticks/resolve/'+rev+'/'+k+'?download=true'))
 assert len(set((r['year'],r['month'],r['symbol']) for r in records))==54
 assert shutil.disk_usage(R).free>10*1024**3+sum(r['size'] for r in records)
 rows=sorted(records,key=lambda r:(r['year'],r['month'],r['symbol'],r['name']))
 (R/'results/index_files.json').write_text(json.dumps(rows,indent=2))
 print(len(rows),sum(r['size'] for r in rows),flush=True)
 with ThreadPoolExecutor(4) as pool:
  for n,_ in enumerate(pool.map(obtain,rows),1):
   if n%10==0:print(n,rows[n-1]['name'],flush=True)
 print('OK')
if __name__=='__main__':run()
