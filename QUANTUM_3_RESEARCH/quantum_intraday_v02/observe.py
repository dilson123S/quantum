"""Solo observación prospectiva. Python -I -B observe.py --watch"""
from pathlib import Path
import os,sys,time,msvcrt,shutil
sys.path.insert(0,str(Path(__file__).resolve().parent))
from observer.logic import *
from observer import feed
D=L/'observer';W=D/'runtime'
def fingerprint():
 verify_old()
 return {p.relative_to(L).as_posix():sha(p) for p in (L/'base.py',L/'observe.py',D/'logic.py',D/'feed.py',L/'preregistro.json',L/'config/protocolo.json')}
def pinned():
 frozen=json.loads((D/'freeze.json').read_bytes())
 check(fingerprint()==frozen['files'],'código alterado')
 return sha(D/'freeze.json')
def status(db,identity,detail,diag):
 data={}
 for s in TARGET:
  counts=[db.execute('SELECT COUNT(*) FROM '+n+' WHERE s=?',(s,)).fetchone()[0] for n in ('setups','evaluations','gaps')]
  bars_count={tf:db.execute('SELECT COUNT(*) FROM candles WHERE tf=? AND s=?',(tf,s)).fetchone()[0] for tf in (5,15,60)}
  data[s]=dict(last_bar=get(db,'cursor'+s),setups=counts[0],evaluations=counts[1],gaps_or_closed=counts[2],
    last_evaluation=db.execute('SELECT t,action FROM evaluations WHERE s=? ORDER BY t DESC LIMIT 1',(s,)).fetchone(),
    warmup_bars=bars_count,open_virtual=bool(get(db,'open'+s)),**diag.get(s,{}))
 dump(W/'heartbeat.tmp',dict(pid=os.getpid(),utc=now(),mode='V0_read_only',sealed=identity,started=iso(get(db,'origin')),detail=detail,data=data))
 os.replace(W/'heartbeat.tmp',W/'heartbeat.json')
def main():
 check(sys.dont_write_bytecode and sys.flags.isolated,'usar -I -B')
 signed()
 if sys.argv[1:]==['--seal']:
  with (D/'freeze.json').open('x',encoding='utf8') as f:json.dump(dict(utc=now(),files=fingerprint()),f,indent=2)
  return
 check(sys.argv[1:]==['--watch'],'--watch')
 h=pinned()
 W.mkdir(exist_ok=True)
 lock=(W/'single.lock').open('a+b')
 msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
 db=dbopen(W/'v0.sqlite')
 if not get(db,'identity'):
  check(not db.execute('SELECT COUNT(*) FROM evaluations').fetchone()[0],'mezcla')
  with db:
   put(db,'identity',h);put(db,'origin',feed.clock())
 check(get(db,'identity')==h,'cohorte')
 pid=None;diag={};next_status=0;start=get(db,'origin')
 first=(start+FIVE-1)//FIVE*FIVE+FIVE
 try:
  while not (W/'STOP').exists():
   try:
    room()
    if not pid:pid=feed.connect()
    def read(s,a,b):
     check(a>=start,'anterior al alta')
     return feed.quotes(pid,s,a,b)
    t=feed.clock();recent=(t-180)//FIVE*FIVE
    if t>=next_status:check(h==pinned(),'huella')
    for s in TARGET:
     with db:settle_request(db,s,read,feed.clock)
     due=get(db,'cursor'+s,first-FIVE)+FIVE
     if due<=recent:
      with db:
       if recent>due:
        db.execute('INSERT OR IGNORE INTO gaps VALUES(?,?,?)',(s,due,'interruption_to_'+str(recent)))
       evaluate(db,s,recent,read(s,recent-FIVE,recent-1),feed.clock)
      next_status=0
    if t>=next_status:
     for s in TARGET:
      raw=read(s,max(start,t-30000),t)
      diag[s]=dict(ticks_30s=len(raw[0]),last_tick=iso(raw[0][-1]) if len(raw[0]) else None,matched=True)
     status(db,h,'running',diag)
     next_status=t+30000
    due=min(get(db,'cursor'+s,first-FIVE)+FIVE+180 for s in TARGET)
    time.sleep(max(.02,min(1.,(due-feed.clock())/1000)))
   except Exception as ex:
    status(db,h,'blocked '+str(ex)[:180],{})
    print(now(),type(ex).__name__,str(ex)[:180],flush=True)
    feed.shutdown();pid=None;time.sleep(12)
  status(db,h,'stopped',{})
 finally:
  db.close();feed.shutdown();lock.close()
if __name__=='__main__':main()
