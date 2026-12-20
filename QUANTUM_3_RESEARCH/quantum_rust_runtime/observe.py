"""Manual only. Two passive receivers on one read-only source, no account or trading library."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
import threading
def audit(event,args):
 if event in ('socket.connect','socket.bind','subprocess.Popen','os.system','os.startfile'):raise PermissionError(event)
 if event=='import' and args[0].lower().startswith(('metatrader5','evolution','win32com')):raise PermissionError(event)
 if event=='sqlite3.connect' and args[0]!=(D/'stream.sqlite').as_uri()+'?mode=ro':raise PermissionError('read only')
 if event=='open' and isinstance(args[0],str) and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
  if not Path(args[0]).resolve().is_relative_to(OUT):raise PermissionError(args[0])
def poll(db,t):
 while now()<t+1000:
  try:
   rows=db.execute(SQL+' and f.t=? and c.ref>=? and c.ref<? order by f.j',(t,f'N|{10*t}',f'N|{10*t+4}')).fetchall()
   if rows:return rows
  except sqlite3.OperationalError as e:
   if 'locked' not in str(e):raise
  # No transaction spans retries. This is important on the shared DELETE database.
  time.sleep(.018)
 return []
def rule(mode,vector):
 if mode=='A' and sorted(vector)!=[0,1,2,3]:return {}
 return {j:x for j,x in vector.items() if mode=='A' or x['dependencies'][j]!='missing_mask'}
def evaluate(mode,rows,frames,t,src,chunk,verified,stamp=now):
 v={};fail={};duplicates=set()
 for r in rows:
  j=r[0]
  if j in v:duplicates.add(j);continue
  try:
   x=check_row(r,stamp(),t,src)
   need(x['available']==chunk[3] and verified,'chunk')
   x['feature_input_hash'],x['dependencies']=proof(frames,j,t)
   x['accepted_at']=stamp()
   need(x['accepted_at']<t+1000,'late')
   v[j]=x
  except ValueError as exc:fail[j]=str(exc)
 for j in duplicates:v.pop(j,None);fail[j]='duplicate'
 decision=rule(mode,v)
 for j in range(4):
  if j not in decision:fail.setdefault(j,'no_seal' if j not in v else 'incomplete_batch' if mode=='A' else 'local_missing')
 return dict(t=t,mode=mode,received=list(v.values()),accepted=list(decision),blocked=fail,decision_ms=stamp(),can_send=False)
def run(mode,t,folder):
 out=folder/f'{mode}-{t}.json'
 if out.exists():raise ValueError('duplicate cycle')
 try:
  with ro() as c:
   rows=poll(c,t)
   need(rows,'no_timely_batch')
   chunk=c.execute('select * from chunks where hi=?',(t,)).fetchone()
   need(chunk and chunk[0]==t-STEP,'invalid_window')
   state=c.execute('select pos,source_chain from state').fetchone()
   need(state[0]==t,'source_advanced')
   recent=c.execute('select j,k,raw from bars where t=?',(t,)).fetchall()
  frames={k:list(v) for k,v in baseline.items()}
  for j,k,b in recent:frames[j,k].append(json.loads(b))
  need(sha((prior+chunk[2]).encode())==state[1] and filehash(D/'quotes'/f'{chunk[0]}.npz')==chunk[2],'source_hash')
  resources()
  need(psutil.Process().memory_info().rss<160*2**20,'ram')
  rec=evaluate(mode,rows,frames,t,sha((state[1]+SH).encode()),chunk,True)
  if rec['decision_ms']>=t+1000:raise ValueError('late')
 except Exception as e:
  rec=dict(t=t,mode=mode,received=[],accepted=[],blocked={j:str(e) for j in range(4)},decision_ms=now(),can_send=False)
 rec.update(protocol=filehash(P/'protocol.json'),code=filehash(Path(__file__)))
 immutable(out,rec)
 immutable(out.with_suffix('.seal'),dict(sha=filehash(out),stored=now()))
 print(mode,t,rec['decision_ms']-t,rec['accepted'],rec['blocked'],flush=True)
if __name__=='__main__':
 sys.addaudithook(audit)
 need(len(sys.argv)==3 and sys.argv[1]=='--muestra-manual' and 1<=int(sys.argv[2])<=6,'manual only')
 pins();resources()
 start=now();first=(start//STEP+1)*STEP
 need(first-start>25000,'too close')
 folder=OUT/'prospective';folder.mkdir(exist_ok=True)
 immutable(folder/f'start-{first}.json',dict(start=start,first=first,count=int(sys.argv[2]),protocol=filehash(P/'protocol.json'),code=filehash(P/'observe.py'),shared=filehash(P/'common.py'),authority=False))
 for i in range(int(sys.argv[2])):
  t=first+i*STEP
  while now()<t-20000:time.sleep(max(0,min(2,(t-20000-now())/1000)))
  resources()
  with ro() as db:
   through,prior=db.execute('select pos,source_chain from state').fetchone()
   baseline=tables(db,t-STEP) if through==t-STEP else {}
  workers=[threading.Thread(target=run,args=(m,t,folder)) for m in 'AB']
  time.sleep(max(0,(t+115-now())/1000))
  for w in workers:w.start()
  for w in workers:w.join()
  for m in 'AB':need((folder/f'{m}-{t}.seal').exists(),'audit failed')
