"""Single-use USD demo context reader. Outputs validated raw hour matrices only through its private pipe."""
import sys,os,time,json,datetime as dt,hashlib
from pathlib import Path
V=Path(__file__).resolve().parents[1];sys.path.insert(0,str(V))
import quote_export as q
from quote_export import np,psutil
assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
assert hashlib.sha256((V/'quote_export.py').read_bytes()).hexdigest()==json.loads((V/'consolidation/seal.json').read_bytes())['hash']['quote_export.py']
q.spec=json.loads((V/'frozen/spec.json').read_bytes())
sys.addaudithook(q.restrict)
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
_,identity,disconnect=q.connect()
from MetaTrader5 import copy_ticks_range,symbol_info,COPY_TICKS_ALL
H=3600000
def send():
 def utc(ms):return dt.datetime.fromtimestamp(ms/1000,dt.timezone.utc)
 needed=[49]*4
 for k in range(1,121):
  if not any(needed):break
  start=q.begin-H*k;end=start+H
  assert int(dt.datetime(2026,12,11,tzinfo=dt.timezone.utc).timestamp()*1000)<=start<end<=q.begin
  while not q.room() or time.time()%300>294 or time.time()%300<6:time.sleep(1)
  identity()
  for j,s in enumerate(q.spec['syms']):
   if not needed[j]:continue
   info=symbol_info(s);assert info and info.digits==2 and info.trade_tick_size==.01 and info.currency_profit=='USD' and info.trade_contract_size==q.spec['terms'][s]['contract']
   prev=None
   for i in range(4):
    a=copy_ticks_range(s,utc(start),utc(end),COPY_TICKS_ALL)
    if a is None:time.sleep(.25);continue
    a=a[(a['time_msc']>=start)&(a['time_msc']<end)]
    x=np.column_stack([a['time_msc'],a['bid']*100,a['ask']*100])
    assert np.isfinite(x).all() and (abs(x-np.rint(x))<1e-6).all() and (np.diff(x[:,0])>=0).all() and (x[:,1]>0).all() and (x[:,2]>=x[:,1]).all()
    out=np.rint(x).astype('<i8');del a
    if prev is not None and np.array_equal(prev,out):break
    prev=out
   else:raise ValueError('unverified quotes')
   gap=np.diff(np.r_[start,out[:,0],end]).max()
   if gap<=60000:needed[j]-=1
   sys.stdout.buffer.write(np.array([j,start,len(out),gap],dtype='<i8').tobytes())
   sys.stdout.buffer.write(out.tobytes());sys.stdout.buffer.flush()
   time.sleep(.025)
  identity()
 assert not any(needed)
try:send()
finally:disconnect()
