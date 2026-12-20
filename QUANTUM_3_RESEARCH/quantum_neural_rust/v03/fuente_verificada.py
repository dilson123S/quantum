"""Adaptador de captura. No abre cuentas ni reescribe bloques publicados."""
import sys,hashlib,os,time,json
from pathlib import Path
HERE=Path(__file__).resolve().parent
if not (__debug__ and sys.flags.isolated and sys.dont_write_bytecode):raise RuntimeError('python -I -B')
digest=lambda b:hashlib.sha256(b).hexdigest()
if digest((HERE/'quote_export.py').read_bytes())!='fea4b4bbd6a006ae504c23d74a0be274b8e5de123f50faa47ce63de2a12a5e4c':
 raise RuntimeError('source pin')
sys.path.insert(0,str(HERE))
import quote_export as q
np=q.np
def gap(v,span):
 return int(np.diff(np.r_[np.int64(0),v[:,0],np.int64(span)]).max())
def describe(v,span):
 return dict(count=len(v),gap=gap(v,span),sha=digest(v.tobytes()))
def verified(read,identity,s,l,h,clock,report):
 raw=read(s,l,h)
 span=h-l
 if span!=q.MS or gap(raw,span)<=60000:return raw
 start=clock();mono=time.monotonic_ns()
 def intime():
  return h<=start<=clock()<h+550 and time.monotonic_ns()-mono<300000000
 info=dict(symbol=s,lo=l,hi=h,first_ms=start,original=describe(raw,span))
 def done(reason,value=raw):
  info.update(outcome=reason,at=clock(),selected=digest(value.tobytes()))
  report(info)
  return value
 if not intime():return done('budget')
 identity()
 retry=read(s,l,h)
 info['retry']=describe(retry,span)
 if info['retry']['gap']>60000:return done('still_incomplete')
 # An incomplete read may omit whole timestamps. Reject any change of
 # value, multiplicity or order at an already observed millisecond.
 if not np.array_equal(retry[np.isin(retry[:,0],raw[:,0])],raw):return done('revision')
 if not intime():return done('budget')
 mid=l+span//2
 left=read(s,l,mid)
 if not intime():return done('budget')
 right=read(s,mid,h).copy()
 right[:,0]+=mid-l
 pair=np.concatenate([left,right])
 identity()
 info['split']=describe(pair,span)
 if not np.array_equal(pair,retry):return done('disagreement')
 if not intime():return done('budget')
 return done('confirmed',retry)
def run():
 code=digest(Path(__file__).read_bytes())
 if sys.argv[1:]!=[code]:raise RuntimeError('adapter pin')
 connect=q.connect
 def record(event):
  with (q.D/'integridad_fuente.jsonl').open('a',encoding='ascii') as f:
   f.write(json.dumps(dict(event,pid=os.getpid(),adapter=code),separators=(',',':'))+'\n')
 def checked():
  read,identity,shutdown=connect()
  return lambda s,l,h:verified(read,identity,s,l,h,q.now,record),identity,shutdown
 q.connect=checked
 status=q.status
 def publish(**kw):status(adapter=code,**kw)
 q.status=publish
 q.run()
if __name__=='__main__':run()
