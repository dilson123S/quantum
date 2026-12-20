"""Only public ticks. The acquisition tool has no link to the observer."""
import datetime,hashlib,json,time,shutil,urllib.request as u
from pathlib import Path
V=Path(__file__).resolve().parent
T=V/'scratch'
L=V/'additional.json'
months=['2025-10','2025-11','2025-12','2026-04','2026-05']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def get(url,limit):
 assert url.startswith('https://huggingface.co/')
 with u.urlopen(url,timeout=45) as r:return r.read(limit+1)
if not L.exists():
 a=[]
 for s in ['xauusd','ustech','us500']:
  j=json.loads(get('https://huggingface.co/api/datasets/CarlosSilva1/'+s+'-ticks?blobs=true',4000000))
  for row in j['siblings']:
   p=row['rfilename'];m=p[5:9]+'-'+p[16:18]
   if not p.endswith('.parquet') or m not in months:continue
   a.append(dict(asset=s,month=m,name=Path(p).name,size=row['size'],sha=row['lfs']['sha256'],url=f"https://huggingface.co/datasets/CarlosSilva1/{s}-ticks/resolve/{j['sha']}/{p}"))
 assert len(set((r['asset'],r['month']) for r in a))==15
 L.write_text(json.dumps(dict(utc=str(datetime.datetime.now(datetime.timezone.utc)),protocol=sha(V/'protocol.json'),parts=a),indent=2))
doc=json.loads(L.read_bytes())
assert doc['protocol']==sha(V/'protocol.json')
for k,r in enumerate(doc['parts']):
 p=T/r['name']
 assert r['month'] in months and p.resolve().parent==T and p.suffix=='.parquet'
 if not p.exists():
  assert shutil.disk_usage(V).free>8*2**30
  for j in range(3):
   try:
    b=get(r['url'],r['size'])
    assert len(b)==r['size'] and hashlib.sha256(b).hexdigest()==r['sha']
    with p.open('xb') as f:f.write(b)
    del b;break
   except Exception as e:
    print(k,type(e).__name__,getattr(e,'code',''),flush=True)
    if j==2:raise
    time.sleep(4*(j+1))
 assert sha(p)==r['sha']
 if k%5==0:print(k,len(doc['parts']),flush=True)
print('VERIFIED',len(doc['parts']),sum(r['size'] for r in doc['parts']))

