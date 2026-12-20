"""Independent monitor, invoked by Windows Task Scheduler every minute."""
from contextlib import closing
from datetime import datetime
from html import escape
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from urllib.parse import quote
from zoneinfo import ZoneInfo
from evolution.reporting import publish
from .experience import ROOT,OUT

JOURNAL=OUT/"operations.sqlite3"
BOGOTA=ZoneInfo("America/Bogota")


def connect(path=JOURNAL):
    db=sqlite3.connect(path,timeout=10)
    db.execute("pragma journal_mode=WAL")
    db.executescript("""create table if not exists active(key text primary key,detail text,first_ms integer);
        create table if not exists events(at_ms integer,key text,state text,detail text);
        create table if not exists recovery(name text primary key,last_ms integer);""")
    return db


def transitions(db,issues,now):
    messages=[]
    with db:
        db.execute("begin immediate")
        old=dict(db.execute("select key,detail from active"))
        for key,detail in issues.items():
            detail=str(detail)
            if key not in old:
                messages.append((now,key,"OPEN",detail))
                db.execute("insert into active values(?,?,?)",(key,detail,now))
            elif detail!=old[key]:
                db.execute("update active set detail=? where key=?",(detail,key))
        for key in old.keys()-issues.keys():
            messages.append((now,key,"RESOLVED",old[key]))
            db.execute("delete from active where key=?",(key,))
        db.executemany("insert into events values(?,?,?,?)",messages)
    return messages


def notify(messages):
    opened=[str(d) for _,_,state,d in messages if state=="OPEN"]
    if not opened:return
    script="""Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$n=New-Object System.Windows.Forms.NotifyIcon
try {
 $n.Icon=[System.Drawing.SystemIcons]::Warning
 $n.Visible=$true
 $n.ShowBalloonTip(8000,'Quantum Evolution 2.3',$env:QUANTUM_ALERT_TEXT,[System.Windows.Forms.ToolTipIcon]::Warning)
 Start-Sleep -Seconds 9
} finally { $n.Dispose() }"""
    subprocess.Popen(["powershell.exe","-NoProfile","-NonInteractive","-Command",script],
                     env={**os.environ,"QUANTUM_ALERT_TEXT":" · ".join(opened)[:225]},
                     creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


def recover(db,now):
    import psutil
    found=set()
    for p in psutil.process_iter(["name","cmdline"]):
        if (p.info["name"] or "").lower() not in {"python.exe","pythonw.exe"}:continue
        args=p.info["cmdline"] or []
        if "-m" in args:
            command=tuple(args[args.index("-m")+1:])
            if command:found.add(command)
    if ("evolution23.gold_stop_watch",) not in found:
        # The reader has its own singleton lock and cannot send broker requests.
        with (OUT/"gold_stop_watch.log").open("ab") as log:
            subprocess.Popen([sys.executable,"-B","-m","evolution23.gold_stop_watch"],
                             cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    elif ("evolution23.gold_stop_watch","--surface") not in found:
        status=OUT/"gold_stop_watch.json"
        if status.exists() and not json.loads(status.read_text(encoding="utf8")).get("surface_native"):
            with (OUT/"gold_stop_watch.log").open("ab") as log:
                subprocess.Popen([sys.executable,"-B","-m","evolution23.gold_stop_watch","--surface"],
                                 cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
    startup=Path(os.environ["APPDATA"])/"Microsoft/Windows/Start Menu/Programs/Startup"
    # Do not relaunch retired selectors, even if someone moves a stop marker.
    profiles=(("demo",("evolution.runner","demo"),"evolution.supervisor",
               ROOT/"evolution/results/demo-supervisor.stop","Quantum Evolution Demo.lnk"),)
    for name,worker,supervisor,stop,link in profiles:
        if stop.exists() or (name!='demo' and worker in found) or any(cmd[0]==supervisor for cmd in found):continue
        if name=="demo":
            uri=(ROOT/"evolution/runtime/demo-live.sqlite3").resolve().as_uri()+"?mode=ro"
            with closing(sqlite3.connect(uri,uri=True)) as ledger:
                if ledger.execute("select candidate from authority where id=1").fetchone()!=("evolution-b1-ne-v1",):continue
                # The stop blocks entries, never recovery of the manager. The file above
                # remains the explicit stop for the supervisor itself.
                if ledger.execute("select value from controls where key='stop'").fetchone()!=("latched",):
                    # Only a pinned four-source grant may resume an armed supervisor.
                    from evolution.four_demo import auth
                    if not auth(ledger):continue
                if ledger.execute("select 1 from controls where key='flatten'").fetchone():continue
        last=db.execute("select last_ms from recovery where name=?",(name,)).fetchone()
        if last and now-last[0]<180000:continue
        target=startup/link
        if not target.exists():raise FileNotFoundError(link)
        with db:db.execute("insert or replace into recovery values(?,?)",(name,now))
        os.startfile(str(target))


def panel(issues,events,stamp):
    links=['<a href="../../evolution20/results/dashboard.html">Historial de estrategias retiradas</a>',
           '<a href="gold_stop_watch.json">Vigilancia de stops XAUUSD</a>',
           '<a href="gold_surface.json">Gráficos, permisos y exposición MT5</a>',
           '<a href="fill_audit.json">Auditoría de ejecuciones MT5</a>']
    for prefix,title in (("diario","Informe diario"),("semanal","Informe semanal")):
        reports=sorted((OUT/"reports").glob(prefix+"_*.md"))
        if reports:links.append(f'<a href="reports/{quote(reports[-1].name)}">{title}</a>')
    def local(ms):return datetime.fromtimestamp(ms/1000,BOGOTA).strftime("%Y-%m-%d %H:%M:%S")
    current="".join("<li>"+escape(str(v))+"</li>" for v in issues.values()) or "<li>Sin incidencias activas.</li>"
    recent="".join(f"<li>{local(ms)} · {escape(state)} · {escape(str(k))} · {escape(str(desc))}</li>" for ms,k,state,desc in events)
    content=f"""<!doctype html><html lang="es"><meta charset="utf-8"><meta http-equiv="refresh" content="60">
    <title>Quantum Evolution · operación autónoma</title><style>body{{font:16px system-ui;max-width:68rem;margin:3rem auto;padding:0 1rem;color:#16333d}}li{{margin:.5rem 0}}</style>
    <h1>Quantum Evolution 2.3 · Deriv-Demo</h1><p>Última supervisión {local(stamp)} · Bogotá</p>
    <p>{' · '.join(links)}</p><h2>Alertas activas</h2><ul>{current}</ul>
    <h2>Historial reciente</h2><ul>{recent}</ul></html>"""
    publish(OUT/"operacion.html",content)


def once():
    from . import health,fill_audit,periodic
    now=int(time.time()*1000)
    issues={};status={}
    with closing(connect()) as db:
        for name,job in (("salud",health.inspect),("ejecuciones",fill_audit.run),
                         ("recuperación",lambda:recover(db,now)),("reportes",periodic.run)):
            try:
                result=job()
                if name=="salud":
                    issues.update(result["incidents"]);status[name]=result
                    detail=result["details"]
                    with db:
                        db.execute("create table if not exists process_history(at_ms integer,role text,body text,primary key(at_ms,role))")
                        for role in ("demo",):
                            snapshot=dict(detail.get(role+".published",{}),workers=detail.get(role+".worker.process"),
                                          supervisors=detail.get(role+".supervisor.process"))
                            db.execute("insert or ignore into process_history values(?,?,?)",(now,role,json.dumps(snapshot)))
                elif name=="ejecuciones":
                    status[name]=result["status"]
                    for issue in result["alerts"]:issues["fill:"+str(issue)]=str(issue)
                else:status[name]="ok"
            except Exception as exc:
                issues["watchdog:"+name]=f"{name}: {type(exc).__name__}: {exc}"
                if name in ("salud","ejecuciones"):
                    # A failed detector cannot establish recovery of its previous incidents.
                    for key,detail in db.execute("select key,detail from active"):
                        if not key.startswith("watchdog:") and (key.startswith("fill:")==(name=="ejecuciones")):issues[key]=detail
        ended=int(time.time()*1000)
        messages=transitions(db,issues,ended)
        events=db.execute("select * from events order by rowid desc limit 30").fetchall()
        panel(issues,events,ended)
        publish(OUT/"operations.json",json.dumps(dict(start_ms=now,end_ms=ended,pid=os.getpid(),
                status=status,incidents=issues),ensure_ascii=False,indent=2,default=str))
        notify(messages)


if __name__=="__main__":
    if sys.argv[1:]!=["once"]:raise SystemExit("python -m evolution23.watchdog once")
    import msvcrt
    OUT.mkdir(exist_ok=True,parents=True)
    with (OUT/"operations.lock").open("a+b") as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except PermissionError:sys.exit(0)
        once()
