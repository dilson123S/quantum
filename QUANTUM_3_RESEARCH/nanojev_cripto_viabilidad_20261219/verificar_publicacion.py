"""Valida las tablas de cobertura publicadas, con Python estándar y sin MT5."""
import csv
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def table(name):
    with (ROOT / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check():
    for line in (ROOT / "SHA256.txt").read_text(encoding="ascii").splitlines():
        digest, name = line.split("  ", 1)
        require(Path(name).name == name, "Nombre no válido")
        data = (ROOT / name).read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, name)
    rows = {row["symbol"]: row for row in table("muestra.csv")}
    total = rows.pop("global")
    require(set(rows) == {"BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"}, "Instrumentos")
    days, months = table("bajas_diarias.csv"), table("meses.csv")
    for symbol, row in rows.items():
        daily = [entry for entry in days if entry["symbol"] == symbol]
        require(len({d["day"] for d in daily}) == len(daily), symbol)
        for key, fields in [
            ("floor_min", ["eligible"]),
            ("noquote", ["noquote"]),
            ("geometry", ["distance"]),
            ("missing90", ["gap", "stale_start", "stale_15_30_60", "stale_90"]),
            ("labels", ["eligible", "spread_floor", "minimum"]),
        ]:
            require(sum(int(d[k]) for d in daily for k in fields) == int(row[key]), symbol + " " + key)
        monthly = [m for m in months if m["sym"] == symbol]
        require(len({m["t"] for m in monthly}) == len(monthly) == 13, symbol)
        for key, column in [("labels", "labels"), ("context", "context"), ("floor_min", "viable")]:
            require(sum(int(m[column]) for m in monthly) == int(row[key]), symbol + " " + key)
    for column in ["labels", "context", "floor_min"]:
        require(sum(int(d[column]) for d in rows.values()) == int(total[column]), column)
    joint = table("coincidencias.csv")
    require(sum(int(d["timestamps"]) for d in joint) == int(total["times_floor"]), "Instantes")
    require(sum(int(d["timestamps"]) * int(d["instruments"]) for d in joint) == int(total["floor_min"]), "Solapamiento")
    splits = [row for row in table("particion.csv") if row["symbol"] == "global"]
    require(len(splits) == 5 and int(total["floor_min"]) - sum(int(d["floor_min"]) for d in splits) == 17, "Purga")
    require(sum(int(d["ticks"]) for d in table("inventario.csv")) == 289453899, "Inventario")
    print("OK", total["floor_min"], "ejemplos en", total["times_floor"], "instantes. Solo agregados.")


if __name__ == "__main__":
    check()
