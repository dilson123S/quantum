import datetime as dt,sys,time,pathlib,json,hashlib,shutil,psutil
P=pathlib.Path(__file__).resolve().parent;V=P.parent;D=V/'live'
def snap():
 now=time.time()
 def get(f):
  for _ in range(8):
   try:return json.loads((D/f).read_bytes())
   except (PermissionError,ValueError):time.sleep(.1)
  raise RuntimeError(f)
 feed=get('feed.json');status=get('status.json')
 cpu=[]
 for role,pid in [('feed',feed['pid']),('observer',status['pid'])]:
  p=psutil.Process(pid)
  secs=now-p.create_time()
  use=p.cpu_times()
  cpu.append(dict(role=role,pid=pid,threads=p.num_threads(),rss_mib=p.memory_info().rss/2**20,
   age_seconds=secs,mean_pct_one_cpu=100*(use.system+use.user)/max(secs,.01),priority=str(p.nice())))
 return dict(utc=dt.datetime.now(dt.timezone.utc).isoformat(),available_gib=psutil.virtual_memory().available/2**30,
   free_gib=shutil.disk_usage(D).free/2**30,quotes_mib=sum(f.stat().st_size for f in (D/'quotes').glob('*.npz'))/2**20,
   db_mib=(D/'stream.sqlite').stat().st_size/2**20,processes=cpu,source=feed,status=status)
if __name__=='__main__':
 x=snap()
 (P/'evidence'/('resources_'+str(int(time.time()))+'.json')).write_text(json.dumps(x,indent=1))
 print({k:v for k,v in x.items() if k not in ('source','status')})
