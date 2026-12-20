"""Verificación pública puntual sin almacenar ni distribuir cotizaciones."""
import json,urllib.request as web,lzma,struct,concurrent.futures as cf,datetime,hashlib,os
symbols='USATECHIDXUSD USA500IDXUSD USA30IDXUSD DEUIDXEUR JPNIDXJPY XAGUSD GBPUSD EURUSD LIGHTCMDUSD'.split()
def probe(t):
 s,day=t;d=datetime.date.fromisoformat(day)
 url=f'https://datafeed.dukascopy.com/datafeed/{s}/{d.year}/{d.month-1:02d}/{d.day:02d}/14h_ticks.bi5'
 r=dict(id=s,day=day,hour='14 UTC',url=url,utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
 try:
  with web.urlopen(url,timeout=12) as x:buf=x.read(8000000)
  v=list(struct.iter_unpack('>IIIff',lzma.decompress(buf)))
  assert len(v)>0 and all(0<=t<3600000 and a>=b>0 for t,a,b,*_ in v)
  assert all(x[0]<=y[0] for x,y in zip(v,v[1:]))
  r.update(ok=True,ticks=len(v),first_ms=v[0][0],last_ms=v[-1][0],max_gap=max([b[0]-a[0] for a,b in zip(v,v[1:])] or [0]),sha256=hashlib.sha256(buf).hexdigest())
 except Exception as e:r.update(ok=False,error=str(e)[:160])
 return r
with cf.ThreadPoolExecutor(3) as ex:
 data=list(ex.map(probe,[(s,d) for d in ['2024-06-12','2023-10-11'] for s in symbols]))
print([(x['id'],x.get('ticks',x.get('error'))) for x in data])
open('results/probes.json','w').write(json.dumps(data,indent=2))
