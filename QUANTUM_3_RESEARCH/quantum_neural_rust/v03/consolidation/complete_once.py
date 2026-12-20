"""Limited user, bootstrap only; inert once the verified context exists."""
import os,sys,time,pathlib,subprocess,json,hashlib,msvcrt
P=pathlib.Path(__file__).resolve().parent
assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
V=P.parent;D=V/'live';A=P/'evidence'
sys.path.insert(0,str(V))
import psutil
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
f=(P/'once.lock').open('a+b');f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
def ready():
 return (P/'initial_H1.json').exists() and (A/'context_audit.json').exists()
def busy():
 for p in psutil.process_iter(['name','cmdline']):
  if (p.info['name'] or '').lower() not in ['python.exe','pythonw.exe']:continue
  if any(x.lower().replace('/','\\').endswith(('v03\\consolidation\\seed.py','v03\\consolidation\\prior_read.py')) for x in p.info['cmdline'] or []):return True
 return False
def guard():
 try:
  feed=json.loads((D/'feed.json').read_bytes())
  return feed['state'] in ('synced','watching','context') and abs(time.time()-feed['ms']/1000)<40 and psutil.virtual_memory().available>1.4*2**30 and not busy()
 except (OSError,ValueError):return False
while not ready() and not (D/'STOP').exists():
 if not guard():time.sleep(12);continue
 if (P/'initial_H1.json').exists():raise RuntimeError('partial context; inspect before retrying')
 with (A/'resume.log').open('ab') as log:
  cp=subprocess.run([str(V.parent/'.venv/Scripts/python.exe'),'-I','-B','-u',str(P/'seed.py')],stdout=log,stderr=log,stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
 if cp.returncode:time.sleep(180)
if ready():assert hashlib.sha256((P/'initial_H1.json').read_bytes()).hexdigest()==json.loads((A/'context_audit.json').read_bytes())['context_sha']
