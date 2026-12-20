"""Per-user restart supervision for the 2.0 shadow process only."""
import msvcrt
import os
import subprocess
import sys
import time
from .rules import OUT
from specialist_lab.observer import publish,now
def main():
    with (OUT/"supervisor.lock").open("a+b") as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except PermissionError:return
        while not (OUT/"stop.request").exists():
            with (OUT/"observer.log").open("ab",buffering=0) as log:
                p=subprocess.Popen([sys.executable,"-B","-m","evolution20.observer"],cwd=OUT.parents[1],stdout=log,stderr=log,stdin=subprocess.DEVNULL)
                while p.poll() is None:
                    publish(OUT/"supervision.json",dict(supervisor=os.getpid(),observer=p.pid,at_ms=now()))
                    time.sleep(5)
            time.sleep(3)
if __name__=="__main__":main()
