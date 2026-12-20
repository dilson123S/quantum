"""Per-user supervisor for the authorized demo worker. No service installation."""
import argparse
from contextlib import closing
import ctypes
import json
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

from .memory import ROOT, RESULTS, utc, now_ms
from .reporting import publish
from .demo_live import LIVE_DB

STOP = RESULTS / "demo-supervisor.stop"
SOURCE_SHA=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def outside_job():
    kernel = ctypes.windll.kernel32
    flag = ctypes.c_long()
    if not kernel.IsProcessInJob(ctypes.c_void_p(-1), None, ctypes.byref(flag)):
        return None
    return not bool(flag.value)


def existing_worker():
    import psutil
    matches=[]
    for proc in psutil.process_iter(["name","cmdline"]):
        if (proc.info["name"] or "").lower() not in ("python.exe","pythonw.exe"):continue
        args=proc.info["cmdline"] or []
        if "-m" not in args or args[args.index("-m")+1:]!=["evolution.runner","demo"]:continue
        try:
            if Path(proc.cwd()).resolve()==ROOT.parent.resolve():matches.append(proc)
        except psutil.NoSuchProcess:continue
    if len(matches)>1:raise RuntimeError("Multiple demo workers: supervision cannot choose an owner")
    if not matches:return None
    worker=matches[0]
    heartbeat=json.loads((RESULTS/"observer.json").read_text(encoding="utf8"))
    if (heartbeat.get("pid")!=worker.pid or heartbeat.get("connection")!="Deriv-Demo"
            or Path(worker.exe()).resolve().parent!=Path(sys.executable).resolve().parent):
        raise RuntimeError("Demo worker identity could not be verified")
    return worker

def run(*, logon=False):
    import msvcrt
    with (RESULTS/"supervisor.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except PermissionError:
            return
        if logon:
            if STOP.exists():
                return
            with closing(sqlite3.connect(LIVE_DB.resolve().as_uri()+"?mode=ro",uri=True)) as db:
                if db.execute("SELECT candidate FROM authority WHERE id=1").fetchone()!=("evolution-b1-ne-v1",):
                    return
        attempts=0
        from .reporting import record_process
        record_process("supervisor",SOURCE_SHA)
        adopted=existing_worker()
        if adopted:
            while adopted.is_running():
                publish(RESULTS/"supervision.json",json.dumps(dict(supervisor_pid=os.getpid(),executor_pid=adopted.pid,
                    utc=utc(now_ms()),restarts=0,outside_windows_job=outside_job(),adopted=True,
                    worker_created=adopted.create_time(),source_sha256=SOURCE_SHA)))
                time.sleep(3)
            if STOP.exists():return
            attempts+=1
        while True:
            with (RESULTS/"demo-worker.log").open("ab",buffering=0) as log:
                proc=subprocess.Popen([sys.executable,"-B","-m","evolution.runner","demo"],cwd=ROOT.parent,
                                      stdin=subprocess.DEVNULL,stdout=log,stderr=log)
                while proc.poll() is None:
                    publish(RESULTS/"supervision.json",json.dumps(dict(supervisor_pid=os.getpid(),executor_pid=proc.pid,
                        utc=utc(now_ms()),restarts=attempts,outside_windows_job=outside_job(),source_sha256=SOURCE_SHA)))
                    time.sleep(3)
            if STOP.exists() and proc.returncode==0:break
            attempts+=1
            time.sleep(min(30,attempts*2))


def main():
    arg=argparse.ArgumentParser()
    arg.add_argument("action",choices=["start","serve","logon","shutdown"])
    action=arg.parse_args().action
    if action in ("serve","logon"):
        run(logon=action=="logon");return
    if action=="shutdown":
        # Latch entries before requesting exit. Worker waits for broker-confirmed flatness.
        from .demo_live import open_live,latch
        with closing(open_live()) as db:latch(db)
        publish(STOP,utc(now_ms()))
        return
    with closing(sqlite3.connect(LIVE_DB.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        if db.execute("SELECT candidate FROM authority WHERE id=1").fetchone()!=("evolution-b1-ne-v1",):
            raise RuntimeError("Autorización demo ausente")
    if STOP.exists():raise RuntimeError("Parada previa registrada; revisar antes de reiniciar")
    flags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    if outside_job() is not True:
        flags |= subprocess.CREATE_BREAKAWAY_FROM_JOB
    with (RESULTS/"demo-supervisor.log").open("ab",buffering=0) as log:
        proc=subprocess.Popen([sys.executable,"-B","-m","evolution.supervisor","serve"],cwd=ROOT.parent,
                              creationflags=flags,stdin=subprocess.DEVNULL,stdout=log,stderr=log,close_fds=True)
        print("Supervisor PID",proc.pid)


if __name__=="__main__":
    main()
