"""One-off quality check of the new live interval only, no backfill or database access."""
import os,sys,time,json,hashlib,datetime as dt
from pathlib import Path
P=Path(__file__).resolve().parent;V=P.parent
import psutil
assert sys.flags.isolated and sys.dont_write_bytecode and __debug__
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
assert hashlib.sha256((V/'quote_export.py').read_bytes()).hexdigest()==json.loads((P/'seal.json').read_bytes())['hash']['quote_export.py']
if psutil.virtual_memory().available<1.50*2**30:sys.exit('RAM')
sys.path.insert(0,str(V))
import quote_export as q
from quote_export import np
q.spec=json.loads((V/'frozen/spec.json').read_bytes())
sys.addaudithook(q.restrict)
assert q.room()
_,pin,disconnect=q.connect()
from MetaTrader5 import copy_ticks_range,COPY_TICKS_ALL
def utc(ms):return dt.datetime.fromtimestamp(ms/1000,dt.timezone.utc)
lo=1797483300000;hi=lo+300000
assert q.begin<lo<hi<q.now()
try:
 for s in q.spec['syms']:
  if not q.room():sys.exit('RAM')
  prev=None
  for _ in range(2):
   pin()
   raw=copy_ticks_range(s,utc(lo),utc(hi),COPY_TICKS_ALL)
   assert raw is not None
   a=raw[(raw['time_msc']>=lo)&(raw['time_msc']<hi)]
   t=a['time_msc'];b=a['bid'];h=a['ask']
   masks=dict(nonpositive=(b<=0)|(h<=0),crossed=h<b,off_grid=(abs(b*100-np.rint(b*100))>=1e-6)|(abs(h*100-np.rint(h*100))>=1e-6),missing=~np.isfinite(b+h),unsorted=np.diff(t,prepend=lo)<0)
   bad=np.flatnonzero(np.logical_or.reduce(list(masks.values())))
   digest=hashlib.sha256(np.stack([t,b,h]).tobytes()).hexdigest()
   if prev is not None:
    print(json.dumps(dict(symbol=s,start=utc(lo).isoformat(),end=utc(hi).isoformat(),n=len(t),repeat=digest==prev,sha=digest,errors={k:int(v.sum()) for k,v in masks.items()},examples=[(utc(int(t[i])).isoformat(),float(b[i]),float(h[i])) for i in bad[:2]])))
   prev=digest
 pin()
finally:disconnect()
