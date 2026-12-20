"""Read-only system counters, cached independently from page navigation."""
import json,subprocess,time,threading
import psutil

_lock=threading.Lock()
_until=0.
_cached={}
def current():
    global _until,_cached
    with _lock:
        if time.monotonic()<_until:return _cached
        d={"cpu_pct":psutil.cpu_percent(interval=.1),"gpu":"Uso por Quantum sin instrumentación"}
        try:
            cmd="Get-ScheduledTaskInfo -TaskName 'Quantum Evolution 2.3 - Supervision' | Select-Object @{n='next';e={$_.NextRunTime.ToUniversalTime().ToString('o')}},LastTaskResult | ConvertTo-Json -Compress"
            r=subprocess.run(["powershell","-NoProfile","-Command",cmd],capture_output=True,timeout=8,creationflags=subprocess.CREATE_NO_WINDOW)
            if r.returncode==0:
                task=json.loads(r.stdout);d.update(próximo_ciclo_utc=task["next"],resultado_tarea=task["LastTaskResult"])
        except (OSError,ValueError,subprocess.TimeoutExpired):pass
        _cached=d;_until=time.monotonic()+45
        return d
