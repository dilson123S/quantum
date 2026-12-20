"""Read-only health snapshot for the persistent, per-user Evolution watchdog."""
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
import csv
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "evolution/results"
SHADOW = ROOT / "evolution20/results"
LAB = ROOT / "specialist_lab/prospective"
OUT = ROOT / "evolution23/results"
SERVICES = (
    ("demo", DEMO, "observer.json", "evolution.supervisor", "evolution.runner"),
    ("shadow", SHADOW, "heartbeat.json", "evolution20.supervisor", "evolution20.observer"),
    ("specialists", LAB, "observer.json", "specialist_lab.observer_supervisor", "specialist_lab.observer"),
)
DATABASES = {
    "live": ROOT / "evolution/runtime/demo-live.sqlite3", "demo": DEMO / "memory.sqlite3",
    "shadow": SHADOW / "shadow.sqlite3", "specialists": LAB / "memory.sqlite3",
    "experience": OUT / "experience.sqlite3",
}
_CACHE = {}
_CACHE_FILE = OUT / "health_cache.json"


def refresh_cache():
    try:
        saved = json.loads(_CACHE_FILE.read_text(encoding="utf8"))
        if saved["schema"] == 1 and isinstance(saved["items"], dict):
            _CACHE.update({k: v for k, v in saved["items"].items()
                           if isinstance(v, list) and len(v) == 2 and isinstance(v[0], (float, int))})
    except (OSError, ValueError, KeyError, TypeError):
        pass


def save_cache():
    tmp = _CACHE_FILE.with_suffix(f".{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(dict(schema=1, items=_CACHE)), encoding="utf8")
        tmp.replace(_CACHE_FILE)
    finally:
        tmp.unlink(missing_ok=True)


def timestamp(value):
    if isinstance(value, (int, float)):
        return value / 1000
    return datetime.fromisoformat(value).timestamp()


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)


def cached(key, seconds, fn):
    now = time.time()
    if key not in _CACHE or not 0 <= now - _CACHE[key][0] < seconds:
        _CACHE[key] = now, fn()
    return _CACHE[key][1]


def guard_held(path):
    # A nonempty read overlaps the protected Windows byte even on zero-length files.
    import pywintypes
    import win32file as win
    handle = win.CreateFile(str(path), win.GENERIC_READ, 7, None, win.OPEN_EXISTING, 0, None)
    try:
        try:
            win.ReadFile(handle, 1)
        except pywintypes.error as exc:
            if exc.winerror == 33:  # ERROR_LOCK_VIOLATION
                return True
            raise
        return False
    finally:
        handle.Close()


def process_inventory():
    import psutil
    found = {}
    unreadable = 0
    for proc in psutil.process_iter(["name"]):
        if (proc.info["name"] or "").lower() not in {"python.exe", "pythonw.exe"}:
            continue
        try:
            args = proc.cmdline()
            if "-m" not in args:
                continue
            invocation = args[args.index("-m") + 1:]
            if not invocation or Path(proc.cwd()).resolve() != ROOT:
                continue
            found.setdefault(tuple(invocation), []).append((proc.pid, proc.ppid()))
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            unreadable += 1
    return found, unreadable


def clock_status():
    output = subprocess.run(["w32tm", "/query", "/status", "/verbose"], capture_output=True,
                            encoding="oem", errors="replace", timeout=8, check=True,
                            creationflags=subprocess.CREATE_NO_WINDOW).stdout
    values = {k.lower().strip(): v.strip() for line in output.splitlines() if ":" in line
              for k, v in [line.split(":", 1)]}
    source = values.get("source") or values.get("origen")
    offset = values.get("phase offset") or values.get("desplazamiento de fase")
    leap = values.get("leap indicator") or values.get("indicador de salto")
    sync_error = values.get("last sync error") or next(
        (v for k, v in values.items() if "error de sincroniz" in k), None)
    return dict(source=source, phase_offset_ms=float(offset.replace(",", ".").rstrip("s"))*1000
                if offset else None, leap=leap, sync_error=sync_error,
                observed_utc=datetime.now(UTC).isoformat())


def startup_links():
    from win32com.client import Dispatch
    import winreg
    shell = Dispatch("WScript.Shell")
    folder = Path(shell.SpecialFolders("Startup"))
    links = {}
    for path in folder.glob("*.lnk"):
        link = shell.CreateShortcut(str(path))
        if Path(link.WorkingDirectory).resolve() != ROOT or Path(link.TargetPath).name.lower() not in {
                "python.exe", "pythonw.exe"}:
            continue
        active = True
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder") as key:
                data, _ = winreg.QueryValueEx(key, path.name)
                active = not data or data[0] not in {3, 7}
        except FileNotFoundError:
            pass
        if active and Path(link.TargetPath).is_file():
            links[path.name] = link.Arguments.split()
    return links


def quick_check(path):
    with closing(readonly(path)) as db:
        return [r[0] for r in db.execute("pragma quick_check(1)")]


def check_demo_mode(db, demo, incidents, details):
    """Distinguish an authenticated four-source pilot from an unlatched retired executor."""
    from evolution import four_demo as four
    grant = four.auth(db)
    if grant is None:
        if demo.get("management_only") is not True or demo.get("entries_enabled") is not False or demo.get("active_strategies") != []:
            incidents["demo.retirement"] = "No se confirmó el modo de solo gestión."
        if four.ctl(db, "stop") != "latched":
            incidents["demo.stop"] = "Falta el bloqueo de nuevas entradas."
        return
    sources = demo.get("demo_sources") or {}
    ready = [k for k, v in sources.items() if v.get("eligible") is True]
    details["four_demo"] = dict(since=grant["since"], ready=ready, sources=sources)
    if (demo.get("four_demo_armed") is not True or demo.get("management_only") is not False
            or demo.get("four_demo_hash") != grant["code"] or demo.get("four_demo_since") != grant["since"]
            or demo.get("four_demo_limits") != grant["risk"] or demo.get("active_strategies") != list(four.ARMS)
            or set(sources) != set(four.ARMS) or demo.get("ready_sources") != ready
            or demo.get("entries_enabled") is not bool(ready) or demo.get("connection") != "Deriv-Demo"
            or demo.get("crypto_demo") or demo.get("champion")):
        incidents["demo.authority"] = "El ejecutor no coincide con el permiso de las cuatro candidatas."
    for key, source in sources.items():
        if source.get("error"):
            incidents["demo.source." + key] = str(source["error"])[:140]


def inspect(*, persist_cache=True):
    """Return JSON-serializable health. Only the optional diagnostics cache is writable."""
    import psutil
    if persist_cache:
        refresh_cache()
    prior_cache = _CACHE.copy()
    now = time.time()
    incidents, unknown, details = {}, {}, {}

    def probe(key, fn):
        try:
            return fn()
        except Exception as exc:
            unknown[key] = f"{type(exc).__name__}: {exc}"
            return None

    def pulse(key, path, limit):
        if not path.is_file():
            incidents[key] = f"Falta {path.name}."
            return {}
        def read():
            record = json.loads(path.read_text(encoding="utf-8-sig"))
            at = timestamp(record.get("utc") or record.get("at_utc") or record.get("at_ms"))
            age = round(now - at, 1)
            details[key] = {"age_s": age, "pid": record.get("pid")}
            if age > limit or age < -10:
                incidents[key] = f"Marca de tiempo fuera de ventana ({age} s)."
            return record
        return probe(key, read) or {}

    proc = probe("process.inventory", process_inventory)
    links = probe("startup.inventory", lambda: cached("startup", 300, startup_links))
    demo = {}
    for role, folder, beat, supervisor, worker in SERVICES:
        if role != "demo":
            details[role+".retired"] = True
            if not (folder / "stop.request").is_file():
                incidents[role+".retirement"] = "Falta el bloqueo del observador retirado."
            if proc is not None and any(args[0] in (worker,supervisor) for args in proc[0]):
                incidents[role+".retirement"] = "Se inició un observador retirado."
            continue
        sup = pulse(f"{role}.supervision", folder / "supervision.json", 35)
        status = pulse(f"{role}.heartbeat", folder / beat, 240)
        if role == "demo":
            demo = status
        spid = sup.get("supervisor_pid") or sup.get("supervisor")
        wpid = sup.get("executor_pid") or sup.get("worker_pid") or sup.get("observer")
        details[f"{role}.published"]=dict(supervisor=spid,worker=wpid,supervised_at=sup.get("utc") or sup.get("at_utc"),
            heartbeat=status.get("pid"),heartbeat_at=status.get("at_utc") or status.get("utc") or status.get("at_ms"),
            supervisor_sha256=sup.get("source_sha256"),worker_sha256=status.get("source_sha256"))
        mismatch=wpid and status.get("pid") and status["pid"] != wpid
        if mismatch:
            incidents[f"{role}.identity"] = f"Supervisor anuncia {wpid}, heartbeat de {status['pid']}."
        if proc is not None:
            found, denied = proc
            for kind, module, claimed in [("supervisor", supervisor, spid), ("worker", worker, wpid)]:
                matches = [(pid, parent) for args, rows in found.items() for pid, parent in rows
                           if args[0] == module and (role != "demo" or
                           args[1:] in ({("serve",), ("logon",)} if kind == "supervisor" else {("demo",)}))]
                key = f"{role}.{kind}.process"
                details[key] = [pid for pid, _ in matches]
                if kind=="worker" and len(matches)>1:
                    incidents[f"{role}.identity"]=f"CRÍTICO: trabajadores simultáneos {details[key]}"
                elif kind=="worker" and mismatch and len(matches)==1 and matches[0]==(wpid,spid):
                    created=probe(key+".created",lambda:psutil.Process(wpid).create_time())
                    beat_time=status.get("utc") or status.get("at_utc") or status.get("at_ms")
                    if created and beat_time and 0<=now-created<60 and timestamp(beat_time)<created:
                        details[key+".handoff"]=incidents.pop(f"{role}.identity")
                if len(matches) != 1:
                    target = unknown if not matches and denied else incidents
                    target[key] = f"{len(matches)} procesos observados para {module}."
                elif ((claimed and matches[0][0] != claimed)
                      or (kind == "worker" and spid and matches[0][1] != spid and not
                          (role=="demo" and sup.get("adopted") is True and claimed==matches[0][0]
                           and sup.get("worker_created") and sup["worker_created"]==probe("demo.adopted_identity",lambda:psutil.Process(claimed).create_time())))):
                    incidents[key] = "El PID o el proceso padre difiere del supervisor registrado."
        for kind in ("worker", "supervisor"):
            key = f"{role}.{kind}.lock"
            path = folder / f"{kind}.lock"
            if not path.exists():
                incidents[key] = f"Falta la guarda de exclusión de {kind}."
            else:
                details[key] = probe(key, lambda: guard_held(path))
                if details[key] is False:
                    incidents[key] = f"Guarda de exclusión libre para {kind}."
        if links is not None:
            tail = {"demo": [supervisor, "logon"], "specialists": [supervisor, "serve"],
                    "shadow": [supervisor]}[role]
            valid = [name for name, args in links.items() if "-m" in args and args[args.index("-m")+1:] == tail]
            details[f"{role}.startup"] = valid
            if len(valid) != 1:
                incidents[f"{role}.startup"] = f"{len(valid)} accesos de inicio de sesión habilitados."
        errors = status.get("errors") or {}
        if status.get("error") or errors.get("service"):
            incidents[f"{role}.service"] = str(status.get("error") or errors["service"])
        if errors:
            details[f"{role}.errors"] = errors
        if role == "specialists" and status.get("orders_enabled") is True:
            incidents["specialists.authority"] = "El observador anuncia envío de órdenes habilitado."

    clock = probe("clock.status", lambda: cached("clock", 120, clock_status))
    details["clock"] = clock
    if clock:
        if not clock["source"] or clock["phase_offset_ms"] is None:
            unknown["clock.reference"] = "Windows no informó origen o desplazamiento."
        if (clock["leap"] or "").startswith("3") or (clock["sync_error"] and not re.match(r"^0\b", clock["sync_error"])):
            incidents["clock.sync"] = "Windows informa un reloj sin sincronizar o un error de sincronización."
        if clock["source"] and re.search(r"local cmos|free.running|reloj.*local", clock["source"], re.I):
            incidents["clock.source"] = "Windows informa un origen de hora local."
        if abs(clock["phase_offset_ms"] or 0) > 1000:
            incidents["clock.offset"] = f"Desplazamiento de fase de {clock['phase_offset_ms']:.0f} ms."

    def storage():
        free = shutil.disk_usage(ROOT).free
        details["storage_free_bytes"] = free
        if free < 1024**3:
            incidents["storage.free"] = "Queda menos de 1 GiB en el volumen del proyecto."
    probe("storage", storage)
    for name, path in DATABASES.items():
        key = f"sqlite.{name}"
        if not path.is_file():
            incidents[key] = f"Falta la base {path.name}."
            continue
        result = probe(key, lambda: cached(key, 900, lambda: quick_check(path)))
        details[key] = result
        if result and result != ["ok"] or key in unknown and any(
                x in unknown[key].lower() for x in ("malformed", "not a database")):
            incidents[key] = "SQLite detectó una base dañada."
            unknown.pop(key, None)
    details["management_only"] = demo.get("management_only")
    def reconciliation():
        with closing(readonly(DATABASES["live"])) as db:
            check_demo_mode(db, demo, incidents, details)
            counts = dict(db.execute("select state,count(*) from intents group by state"))
            open_count = db.execute("""select coalesce(sum(json_array_length(report,'$.positions')),0)
                                       from intents where state='OPEN'""").fetchone()[0]
            unsettled = db.execute("""select count(*) from intents where state not in ('OPEN','CLOSED','REJECTED')
                and attempted_ms < ?""", (int((now-240)*1000),)).fetchone()[0]
            last = db.execute("select max(attempted_ms) from intents").fetchone()[0]
        details["mt5"] = dict(connection=demo.get("connection"), observed_positions=demo.get("evolution_positions"),
                             reported_unresolved=demo.get("unresolved_intents"), stored_states=counts,
                             reconciled_positions=open_count)
        if demo and demo.get("connection") != "Deriv-Demo":
            incidents["mt5.connection"] = "El ejecutor no confirma la conexión Deriv-Demo."
        if counts.get("PROTECTION_MISMATCH") or counts.get("UNKNOWN") or unsettled:
            incidents["mt5.reconciliation"] = f"Intenciones pendientes de reconciliación o protección: {counts}."
        if demo.get("connection") == "Deriv-Demo":
            recent = timestamp(demo["at_utc"])
            if demo.get("evolution_positions") is None:
                unknown["mt5.positions"] = "Falta el inventario del ejecutor."
            elif (not last or last / 1000 < recent-5) and demo["evolution_positions"] != open_count:
                incidents["mt5.positions"] = "El inventario MT5 publicado difiere de las posiciones reconciliadas."
    probe("mt5.reconciliation.read", reconciliation)
    probe("quotes", lambda: inspect_quotes(demo, now, details, incidents, unknown))
    counts = probe("experience.coverage", lambda: cached("coverage", 180, coverage))
    details["experience.missing"] = counts
    if counts and any(counts.values()):
        incidents["experience.coverage"] = f"Registros sellados hace más de seis minutos ausentes del índice: {counts}."
    if persist_cache and prior_cache != _CACHE:
        probe("health.cache", save_cache)
    return dict(utc=datetime.fromtimestamp(now, UTC).isoformat(), incidents=incidents, unknown=unknown, details=details)


def coverage():
    """Check rows old enough for several completed synchronization cycles."""
    missing = {}
    cutoff = int((time.time() - 360) * 1000)
    with closing(readonly(DATABASES["experience"])) as db:
        for name, source, column in (("demo", "evolution", "decision_ms"),
                                     ("specialists", "specialists13", "sealed_ms"),
                                     ("shadow", "evolution20", "sealed_ms")):
            db.execute("attach database ? as journal", (DATABASES[name].resolve().as_uri()+"?mode=ro",))
            missing[source] = db.execute(f"""select count(*) from journal.opportunities o
                where o.{column} < ? and not exists (select 1 from main.experiences e
                where e.source=? and e.id=o.id)""", (cutoff, source)).fetchone()[0]
            db.execute("detach journal")
    return missing


def inspect_quotes(demo, now, details, incidents, unknown):
    groups = (("USDJPY", "EURUSD", "GBPUSD"), ("XAUUSD", "XAGUSD"),
              ("US Tech 100", "US SP 500", "Wall Street 30"))
    scans = demo.get("preflight_symbols") or {}
    if not scans:
        unknown["quotes.scan"] = "Falta el muestreo por símbolo."
        return
    def observed_hours():
        with (SHADOW / "universe.csv").open(encoding="utf-8-sig") as handle:
            return {r["symbol"]: json.loads(r["hours_utc_observed"]) for r in csv.DictReader(handle)}
    hours = cached("quote.hours", 3600, observed_hours)
    at = datetime.fromtimestamp(now, UTC)
    details["quotes"] = {}
    for symbols in groups:
        for symbol in symbols:
            key = f"quotes.{symbol}"
            row = scans.get(symbol)
            if not row:
                unknown[key] = "Símbolo ausente del muestreo."
                continue
            scan_age = now-timestamp(row["utc"])
            age = row.get("age_ms")
            # A fresh peer confirms the group's activity on holidays and after maintenance.
            open_peer = any(p != symbol and p in scans and scans[p].get("age_ms") is not None
                            and 0 <= scans[p]["age_ms"] < 60000 and now-timestamp(scans[p]["utc"]) < 120
                            for p in symbols)
            in_hours = at.weekday() < 5 and at.hour in hours.get(symbol, []) and at.hour not in (21, 22)
            details["quotes"][symbol] = dict(sample_age_s=round(scan_age), tick_age_ms=age,
                session_observed=in_hours, active_peer=open_peer, blockers=row.get("blockers", []))
            if scan_age > 240:
                incidents["quotes.scan.stale"] = "El muestreo de cotizaciones lleva más de cuatro minutos sin actualizarse."
            elif len(row.get("blockers", [])) == 1 and row["blockers"][0].startswith("market_closed_"):
                details["quotes"][symbol]["session_observed"] = False
            elif row.get("blockers") == ["stale_quote_session_unverified"]:
                unknown[key] = "Cotización antigua. Falta confirmar la sesión fechada del contrato."
            elif age is None or age > 300000 or age < -5000:
                if in_hours and open_peer:
                    incidents[key] = "Cotización ausente o fuera de ventana con instrumentos comparables activos."
                elif in_hours:
                    unknown[key] = "Sin cotización reciente ni confirmación independiente de sesión abierta."


if __name__ == "__main__":
    print(json.dumps(inspect(persist_cache=False), ensure_ascii=False, indent=2))
