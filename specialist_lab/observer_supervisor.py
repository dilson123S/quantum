"""Per-user supervisor for the independent read-only specialist quote observer."""
import argparse
import ctypes
import json
import msvcrt
import os
from pathlib import Path
import subprocess
import sys
import time

from .observer import DIR,dt,now,publish

ROOT=Path(__file__).resolve().parents[1]


def serve():
    DIR.mkdir(parents=True,exist_ok=True)
    with (DIR/"supervisor.lock").open("a+b") as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except PermissionError:return
        flag=ctypes.c_long()
        success=ctypes.windll.kernel32.IsProcessInJob(ctypes.c_void_p(-1),None,ctypes.byref(flag))
        restarts=0
        while not (DIR/"stop.request").exists():
            with (DIR/"worker.log").open("ab",buffering=0) as log:
                p=subprocess.Popen([sys.executable,"-B","-m","specialist_lab.observer"],cwd=ROOT,
                    stdin=subprocess.DEVNULL,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
                while p.poll() is None:
                    publish(DIR/"supervision.json",dict(supervisor_pid=os.getpid(),worker_pid=p.pid,
                        utc=dt(now()).isoformat(),outside_windows_job=not bool(flag.value) if success else None,
                        restarts=restarts))
                    time.sleep(3)
            restarts+=1
            if not (DIR/"stop.request").exists():time.sleep(min(30,2*restarts))


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("action",choices=["serve","stop"])
    if p.parse_args().action=="serve":serve()
    else:(DIR/"stop.request").write_text(dt(now()).isoformat(),encoding="utf8")
