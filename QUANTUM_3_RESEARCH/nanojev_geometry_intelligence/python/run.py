import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
def launch(name,*args):
 room();p=subprocess.Popen([str(P/'rust/target/release'/f'{name}.exe'),*args],creationflags=subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS)
 child=psutil.Process(p.pid);peak=0;cpu=0
 try:
  while p.poll() is None:
   try:
    peak=max(peak,child.memory_info().peak_wset//2**20);cpu=sum(child.cpu_times()[:2])
    if now()%300000>284000 or now()%300000<7500 or psutil.virtual_memory().available<2600*2**20 or shutil.disk_usage(P).free<7.5*2**30 or (P/'STOP').exists():
     child.suspend();room();child.resume()
   except psutil.NoSuchProcess:break
   time.sleep(.2)
 finally:
  if p.poll() is None:p.terminate()
  p.wait()
 stat(name+' cpu='+str(cpu),peak)
 assert p.returncode==0
if __name__=='__main__':launch(*sys.argv[1:])
