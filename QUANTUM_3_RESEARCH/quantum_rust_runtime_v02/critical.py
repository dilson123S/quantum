"""Local benchmark & isolated candidate. No MT5, credentials, broker, network or external sender."""
import sqlite3,time,queue,ctypes,multiprocessing,threading,hashlib,json,hmac,math
from pathlib import Path
clock=time.perf_counter_ns
wall=lambda:time.time_ns()//1000000
STAGES="market_cut capture_start capture_end features_start features_end inference_start inference_end seal publish_start database_lock_acquired commit receiver_wakeup read ack service_enqueue service_dequeue validation_end request fill".split()
class Trace:
 def __init__(self):
  self.stages={}
 def stamp(self,key):
  assert key in STAGES
  self.stages[key]=(wall(),clock())
 def flatten(self):
  return {'t_'+k+s:v[i] for k in STAGES for i,s in enumerate(['_utc_ms','_mono_ns']) for v in [self.stages.get(k,(None,None))]}
def ddl(db):
 db.executescript("""CREATE TABLE IF NOT EXISTS messages(seq INTEGER PRIMARY KEY,uid TEXT UNIQUE,raw BLOB NOT NULL,sig TEXT NOT NULL,pending INTEGER DEFAULT 1);
 CREATE INDEX IF NOT EXISTS unfinished ON messages(seq) WHERE pending=1;
 CREATE TABLE IF NOT EXISTS consumed(uid TEXT PRIMARY KEY,seq INTEGER UNIQUE,result TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS history(seq INTEGER PRIMARY KEY,status TEXT);""")
def dbopen(path):
 db=sqlite3.connect(path,timeout=.35,isolation_level=None)
 db.execute("pragma synchronous=FULL")
 return db
class Notice:
 def __init__(self,kind):
  self.kind=kind
  if kind=='queue': self.q=queue.Queue(1)
  if kind=='event': self.q=threading.Event()
  if kind=='kernel':
   import uuid
   k=self.k=ctypes.WinDLL('kernel32',use_last_error=True)
   ptr=ctypes.c_void_p
   k.CreateEventW.argtypes=[ptr,ctypes.c_int,ctypes.c_int,ctypes.c_wchar_p];k.CreateEventW.restype=ptr
   k.OpenEventW.argtypes=[ctypes.c_uint32,ctypes.c_int,ctypes.c_wchar_p];k.OpenEventW.restype=ptr
   k.WaitForSingleObject.argtypes=[ptr,ctypes.c_uint32];k.WaitForSingleObject.restype=ctypes.c_uint32
   k.CloseHandle.argtypes=[ptr];k.SetEvent.argtypes=[ptr]
   self.name='Local\\Quantum_Lab_'+uuid.uuid4().hex
   self.a=k.CreateEventW(None,0,0,self.name);self.b=k.OpenEventW(0x100000,0,self.name)
   if not self.a or not self.b:raise ctypes.WinError(ctypes.get_last_error())
  if kind=='pipe': self.a,self.b=multiprocessing.Pipe(False)
  if kind=='rust':
   p=ctypes.CDLL(str(Path(__file__).parent/'work/bounded.dll'));self.dll=p
   ptr=ctypes.c_void_p;p.new_pipe.restype=ptr;p.pop.argtypes=[ptr];p.pop.restype=ctypes.c_uint64
   p.push.argtypes=[ptr,ctypes.c_uint64];p.push.restype=ctypes.c_bool;p.drop_pipe.argtypes=[ptr];p.drop_pipe.restype=None
   self.q=p.new_pipe()
 def notify(self,seq):
  if self.kind=='kernel' and not self.k.SetEvent(self.a):raise ctypes.WinError(ctypes.get_last_error())
  if self.kind=='event':self.q.set()
  elif self.kind=='pipe':self.b.send_bytes(seq.to_bytes(8,'little'))
  elif self.kind=='queue':
   try:self.q.put_nowait(seq)
   except queue.Full:return False
  elif self.kind=='rust':return self.dll.push(self.q,seq)
  return True
 def wait(self):
  k=self.kind
  if k=='event':self.q.wait(.02);self.q.clear()
  elif k=='kernel':
   if self.k.WaitForSingleObject(self.b,20) not in (0,258):raise ctypes.WinError(ctypes.get_last_error())
  elif k=='pipe':
   if self.a.poll(.02):self.a.recv_bytes()
  elif k=='queue':
   try:self.q.get(timeout=.02)
   except queue.Empty:pass
  elif k=='rust':self.dll.pop(self.q)
  else:time.sleep(.002 if k=='poll' else .012)
 def close(self):
  if self.kind=='kernel':self.k.CloseHandle(self.b);self.k.CloseHandle(self.a)
  if self.kind=='pipe':self.a.close();self.b.close()
  if self.kind=='rust':self.dll.drop_pipe(self.q)
def sign(key,raw):return hmac.new(key,raw,'sha256').hexdigest()
def expires(p):
 return not(0<=wall()-p['cut']<1000 and 0<=clock()-p['origin']<1000000000)
def validate(uid,raw,sig,key,pin):
 if not hmac.compare_digest(sig,sign(key,raw)):return 'hash'
 try:
  p=json.loads(raw)
  if p['uid']!=uid or p['epoch']!=pin['epoch'] or p['account']!=pin['account'] or p['hash']!=pin['hash']:return 'identity'
  if p['j'] not in range(4):return 'missing'
  if not p['shared']:return 'shared'
  if not p['fresh']:return 'quote'
  if p['ram']<1600:return 'memory'
  if expires(p):return 'expired'
  if not (p['cut']<=p['sealed']<=wall() and p['sealed']-p['cut']<1000):return 'seal'
  b,s=p['buy'],p['sell']
  if not math.isfinite(b+s) or p['side']!=(0 if max(b,s)<.10 else (1 if b>=s else -1)) or not math.isfinite(p['atr']) or p['atr']<=0:return 'model'
  return 'ok'
 except (TypeError,KeyError,ValueError,OverflowError):return 'incomplete'
class Channel:
 def __init__(self,path,key,pin):
  self.db=dbopen(path);self.pin=pin;self.key=key
 def publish(self,batch,tr):
  d=self.db;tr.stamp('publish_start');d.execute('BEGIN IMMEDIATE');tr.stamp('database_lock_acquired')
  try:
   for item in batch:
    if not d.execute('insert or ignore into messages(seq,uid,raw,sig) values(?,?,?,?)',item).rowcount:
     if d.execute('select seq,uid,raw,sig from messages where uid=?',(item[1],)).fetchone()!=tuple(item):raise ValueError('conflicting_duplicate')
   d.commit()
  finally:
   if d.in_transaction:d.rollback()
  tr.stamp('commit')
 def consume(self,tr,limit=64):
  d=self.db;tr.stamp('receiver_wakeup')
  rows=d.execute("select seq,uid,raw,sig from messages where pending=1 order by seq limit ?",(limit,)).fetchall()
  tr.stamp('read')
  if not rows:return []
  values=[]
  for seq,uid,raw,sig in rows:
   status=validate(uid,raw,sig,self.key,self.pin);values.append((uid,seq,status))
  t=clock();d.execute('begin immediate');tr.ack_lock_ns=clock()-t
  try:
   deliver=[]
   for (uid,seq,status),row in zip(values,rows):
    if d.execute('insert or ignore into consumed values(?,?,?)',(uid,seq,status)).rowcount:
     d.execute("update messages set pending=0 where uid=?",(uid,))
     deliver.append((uid,status,row[2]))
   d.commit()
  finally:
   if d.in_transaction:d.rollback()
  tr.stamp('ack')
  return deliver
 def service(self,records,tr):
  tr.stamp('service_dequeue');out=[]
  for uid,status,raw in records:
   if status=='ok' and expires(json.loads(raw)):status='expired'
   out.append((uid,status))
  tr.stamp('validation_end')
  # Final fail closed. This returns observations only.
  return [(uid,'expired' if why=='ok' and expires(json.loads(r[2])) else why) for (uid,why),r in zip(out,records)]
