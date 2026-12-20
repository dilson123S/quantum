import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
from critical import *
import os,numpy as np,tempfile
from collections import Counter
if len(sys.argv)>1 and sys.argv[1]=='crash':
 d=dbopen(sys.argv[2]);d.execute('begin immediate');d.execute('insert into history values(1,"durable")');d.commit()
 d.execute('begin immediate');d.execute('insert into history values(2,"partial")');os._exit(27)
def crash(path):
 p=subprocess.run([sys.executable,'-I','-B',__file__,'crash',str(path)],creationflags=subprocess.CREATE_NO_WINDOW)
 assert p.returncode==27
 d=dbopen(path);assert d.execute('select * from history').fetchall()==[(1,'durable')] and d.execute('pragma integrity_check').fetchone()==('ok',);d.close()
def sample(n,key,pin,t,c):
 uid=f'lab-{n}';r=dict(pin,uid=uid,cut=t,origin=c,sealed=t,j=n%4,shared=True,fresh=True,ram=3000,atr=940,buy=-.2,sell=.11,side=-1)
 scenario={4:'late',6:'corrupt',8:'broken',10:'absent',12:'dependency',14:'wrong',16:'low',18:'stale',20:'old'}.get(n%250,'normal')
 if scenario=='late':r.update(cut=t-1085,origin=c-1085000000,sealed=t-877)
 if scenario=='absent':r['j']=-1
 if scenario=='dependency':r['shared']=False
 if scenario=='wrong':r['account']='other'
 if scenario=='low':r['ram']=1200
 if scenario=='stale':r['fresh']=False
 if scenario=='old':r.update(cut=t-1100,origin=c-1100000000)
 raw=b'{' if scenario=='broken' else json.dumps(r,sort_keys=True).encode()
 return n,uid,raw,'0'*64 if scenario=='corrupt' else sign(key,raw)
def bench(nm,mode,kind,tmp):
 path=tmp/(nm+'.db');db=dbopen(path)
 assert db.execute('pragma journal_mode='+mode).fetchone()[0].upper()==mode
 ddl(db);db.close();crash(path)
 key=os.urandom(32);pin=dict(epoch=12345,hash='frozen-v1',account='LOCAL_SIMULATOR')
 pub=Channel(path,key,pin);notice=Notice(kind);sent=threading.Event();shutdown=threading.Event()
 consume=queue.Queue(1);traces={};logs=[];expected=Counter();status=Counter();seen=set()
 def reader():
  q=Channel(path,key,pin)
  try:
   while not shutdown.is_set():
    assert not q.db.in_transaction
    notice.wait()
    if shutdown.is_set():break
    token=q.db.execute('select seq from messages where pending=1 order by seq asc limit 1').fetchone()
    if not token:continue
    tr=traces[token[0]]
    if tr.scenario=='occupied':time.sleep(.095)
    chunk=q.consume(tr)
    if chunk:
     tr.stamp('service_enqueue');consume.put((tr,chunk),timeout=3)
  finally:q.db.close()
 def start():
  w=threading.Thread(target=reader,daemon=True);w.start();return w
 w=start()
 def halt():
  shutdown.set();notice.notify(1);w.join(3);assert not w.is_alive()
 for i in range(625):
  if i%80==0:room()
  if i==310:
   halt();shutdown.clear();w=start()
  tr=Trace()
  tr.scenario={1:'occupied',2:'contention',3:'busy',4:'saturated',5:'concurrent_read',6:'late_delivery',7:'lost_notification'}.get(i%100,'ordinary')
  tr.stamp('market_cut');t,c=tr.stages['market_cut']
  if tr.scenario=='late_delivery':t-=960;c-=960000000;tr.stages['market_cut']=(t,c)
  chunk=[sample(1+i*16+j,key,pin,t,c) for j in range(16)]
  for v in chunk:
   traces[v[0]]=tr;expected[validate(v[1],v[2],v[3],key,pin)]+=1
  if tr.scenario=='contention':
   acquired=threading.Event()
   def busy():
    d=dbopen(path);d.execute('begin immediate');acquired.set()
    # Deliberately occupy the isolated writer with actual SQLite work, never sleep in a transaction.
    d.execute('with recursive a(x) as (values(0) union all select x+1 from a where x<42000) select sum(x) from a').fetchone()
    d.rollback();d.close()
   b=threading.Thread(target=busy);b.start();assert acquired.wait(2)
  if tr.scenario=='concurrent_read':
   def scan():
    d=dbopen(path);d.execute('select sum(length(raw)) from messages').fetchall();d.close()
   b=threading.Thread(target=scan);b.start()
  pub.publish(chunk[::-1]+chunk[:1],tr)
  if tr.scenario!='lost_notification':notice.notify(chunk[0][0])
  if tr.scenario=='saturated':
   for _ in range(8):notice.notify(chunk[0][0])
   q=queue.Queue(1);q.put(1)
   try:q.put_nowait(2);raise AssertionError()
   except queue.Full:pass
  if tr.scenario in ('contention','concurrent_read'):b.join()
  u,data=consume.get(timeout=3);assert u==tr and len(data)==16
  if tr.scenario in ('busy','late_delivery'):time.sleep(.065)
  items=pub.service(data,tr)
  for id,why in items:
   assert id not in seen;seen.add(id);status[why]+=1
   if why=='ok':
    r=json.loads(chunk[int(id[4:])-i*16-1][2])
    assert tr.stages['validation_end'][1]-r['origin']<1000000000 and tr.stages['validation_end'][0]-r['cut']<1000
  def elapsed(a,b):return (tr.stages[b][1]-tr.stages[a][1])/1e6
  logs.append(dict(architecture=nm,scenario=tr.scenario,first=chunk[0][0],n=16,lock_ms=elapsed('publish_start','database_lock_acquired'),ack_lock_ms=tr.ack_lock_ns/1e6,publish_ms=elapsed('publish_start','commit'),deliver_ms=elapsed('commit','validation_end'),total_ms=elapsed('publish_start','validation_end'),end_ms=elapsed('market_cut','validation_end'),**tr.flatten()))
 halt();notice.close()
 assert len(seen)==10000
 for k in ('hash','shared','identity','memory','quote','missing','incomplete'):assert expected[k]==status[k]==40
 q=Channel(path,key,pin);assert not q.consume(Trace());q.db.close()
 assert pub.db.execute('select count(*) from consumed').fetchone()[0]==10000
 pub.db.close()
 result=dict(architecture=nm,journal=mode,count=10000,batches=625,ok=status['ok'],rejected=10000-status['ok'],expired=status['expired'],expired_input=expected['expired'],lost=0,double_delivery=0,deliberate_duplicate=625,crash_recovery=True,**{k:status[k] for k in ('hash','shared','identity','memory','quote','missing','incomplete')})
 for scope,values in [('all',logs),('ordinary',[r for r in logs if r['scenario']=='ordinary'])]:
  for metric in ('lock_ms','ack_lock_ms','publish_ms','deliver_ms','total_ms'):
   for label,v in zip(['p50','p95','p99','p999','max'],np.percentile([r[metric] for r in values],[50,95,99,99.9,100])):
    result[scope+'_'+metric+'_'+label]=round(v,5)
 write(W/(nm+'.csv'),logs)
 print(nm,status['ok'],status['expired'],result['ordinary_total_ms_p99'],flush=True)
 log(nm);return result,logs
def main():
 all_rows=[];summary=[]
 with tempfile.TemporaryDirectory(dir=W,ignore_cleanup_errors=True) as t:
  for nm,mode,kind in [('A12','DELETE','original'),('A2','DELETE','poll'),('Bwal','WAL','poll'),('Cqueue','DELETE','queue'),('WinEvent','DELETE','event'),('WinPipe','DELETE','pipe'),('Drust','DELETE','rust')]:
   room();r,detail=bench(nm,mode,kind,Path(t));summary.append(r);all_rows+=detail
   write('transport_benchmark.csv',summary)
 write('transport_trace.csv',all_rows)
 write('sqlite_contention.csv',[x for x in all_rows if x['scenario'] in ('concurrent_read','contention')])
 write('deadline_failures.csv',[x for x in all_rows if x['end_ms']>=1000])
if __name__=='__main__':main()
