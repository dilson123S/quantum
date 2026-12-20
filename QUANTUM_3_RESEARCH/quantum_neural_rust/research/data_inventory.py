from pathlib import Path
import sys, json, os, hashlib, datetime as dt, shutil

W = Path(__file__).resolve().parents[1]
R = W / "results"
C = W.parent / "consolidacion_20261216"
P = W.parent / "quantum_intraday_lab"
CFG = json.loads((W / "config/design.json").read_bytes())
SY = CFG["symbols"]


def sha(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()


def save(name, obj):
    (R / name).write_text(
        json.dumps(obj, indent=2, ensure_ascii=False, default=str, allow_nan=False),
        encoding="utf8",
    )


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def guard():
    assert sys.flags.isolated and sys.dont_write_bytecode and __debug__

    def deny(k, a):
        if k in (
            "socket.connect",
            "socket.bind",
            "sqlite3.connect",
            "os.system",
            "os.startfile",
        ) or (
            k == "import"
            and a[0].lower().split(".")[0]
            in ("metatrader5", "evolution", "win32com", "captura", "lector")
        ):
            raise PermissionError(k)
        if k == "open" and isinstance(a[0], str) and a[0].lower() != os.devnull:
            f = os.path.normcase(os.path.abspath(a[0]))
            if any(
                x in f
                for x in (
                    "\\observer\\",
                    "\\reservas\\",
                    "\\evolution\\",
                    "\\prospectivo\\",
                    "k0_transicion",
                    "k0_lab_paralelo",
                    "\\operacion\\",
                )
            ):
                raise PermissionError("reserva")
            if a[2] & (
                os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
            ) and not f.startswith(os.path.normcase(str(W)) + os.sep):
                raise PermissionError("escritura externa")

    sys.addaudithook(deny)


def room():
    import psutil, time

    for f, limit in [
        ("evolution/results/observer.json", 60),
        ("evolution/results/supervision.json", 45),
    ]:
        if (
            os.name == "nt"
            and (W.parent.parent / "quantum" / f).exists()
            and time.time() - (W.parent.parent / "quantum" / f).stat().st_mtime > limit
        ):
            raise RuntimeError("Protección de continuidad " + f)
    if (
        shutil.disk_usage(W).free < 6 * 2**30
        or psutil.virtual_memory().available < 1.4 * 2**30
    ):
        raise RuntimeError("reserva de recursos")


def init():
    sys.path.insert(0, str(P))
    from common import day
    from data.tick_reader import tape, book
    from data.session_calendar import trading
    from common import I

    global days, ticks, contracts, begin, end
    begin, end = map(day, CFG["allowed"])
    days = trading("A") + trading("B")

    def ticks(s, d):
        if s not in SY or not begin <= d < end:
            raise PermissionError("fuera de A+B y precarga")
        return tape(s, d)

    contracts = I
    return book


def inventory():
    fn = W / "config/design.json"
    obj = {"utc": utc(), "sha256": sha(fn), "design": CFG}
    if (R / "experiment_manifest.json").exists():
        assert json.loads((R / "experiment_manifest.json").read_bytes())[
            "sha256"
        ] == sha(fn)
    else:
        save("experiment_manifest.json", obj)
    book = init()
    from common import Q5

    inv = {}
    for s in SY:
        rows = book(s)
        inv[s] = {
            "ticks": sum(int(rows[i]["ticks"]) for i in range(begin, end)),
            "contract": contracts[s],
            "daily": {i: rows[i]["sha256"] for i in range(begin, end)},
            "index": sha(Q5 / "market" / s / "used_coverage.csv"),
        }
    refs = [
        C / "results" / ("portfolio_" + v + ".csv")
        for v in ("comparison", "trades", "rejections", "daily", "risk")
    ] + [
        C / "book.py",
        C / "results/contracts.csv",
        C / "cache/trades.csv",
        W.parent / "portabilidad_tanda1_20261215/k0_original.csv",
    ]
    save(
        "data_manifest.json",
        dict(
            period=CFG["allowed"],
            used="Q5 Deriv A+B históricos previamente usados, calentamiento 2025. Sin evidencia nueva. S y reservas excluidas.",
            symbols=inv,
            units="UTC ms, ticks de 0.01 USD por unidad, USD por contrato. Sin financiación por ventana intradía. Cargo conservador, grupo histórico sin certificar.",
            files={str(x.relative_to(W.parent)): sha(x) for x in refs},
        ),
    )
    print({s: v["ticks"] for s, v in inv.items()}, len(days))
