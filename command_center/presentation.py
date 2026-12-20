"""Public slide data. Project explicit display fields before they reach the browser."""
from . import data, intel


def select(rows, keys):
    return [{k: r[k] for k in keys.split() if k in r} for r in rows]


def slide(name):
    fields = {
        "overview": "symbol regime age_ms",
        "brain": "id nombre estado arquitectura función versión autoridad predicciones",
        "strategies": "strategy symbol timeframe session origin authority status descripcion risk_limit_pct",
        "memory": "procedencia estado experiencias elegibles",
        "risk": "límite porcentaje usd",
        "performance": "origin unit sample n net win_rate_pct pf expectancy_r dd",
        "research": "etapa título tipo fecha",
        "decisions": "symbol strategy procedencia clasificación motivo registros sealed_ms",
        "health": "componente age_s",
    }
    if name not in fields:
        raise ValueError("Unknown slide")
    provider = intel if name in ("brain", "memory", "research") else data
    if name == "decisions":
        from .adaptive import decisions
        raw = decisions({"limit": 100})
    else:
        raw = provider.dispatch(name, {"limit": 100})
    sections = raw.get("sections", {})
    public = dict(title=raw["title"], source="Quantum Evolution · presentación", asof=raw["asof"],
                  rows=select(raw.get("rows", []), fields[name]), sections={})
    if name == "overview":
        public.update({k:raw.get(k) for k in ("version","online","positions","server","realized","exposure","pending_orders")})
        public["equity_curve"] = select(raw["equity_curve"], "time equity balance")
        public["account"] = select([raw["account"]],"broker account margin_free profit equity balance currency")[0]
        public["quotes"] = public["rows"]
        public["sections"]["Núcleo demo"] = select(sections["Núcleo demo"], "estrategia estado")
    elif name == "brain":
        public["sections"]["conexiones"] = select(sections["conexiones"], "desde hasta relación")
    elif name == "performance":
        public["sections"]["Balance y equity de cuenta"] = select(sections["Balance y equity de cuenta"], "time balance equity")
    elif name == "memory":
        public["sections"]["Progreso de entrenamiento"] = select(sections["Progreso de entrenamiento"],
            "elegibles objetivo_inicial nuevas_desde_ajuste nuevas_por_revisión faltan_para_próximo_ajuste estado")
    elif name == "health":
        public["rows"] = [r for r in public["rows"] if "age_s" in r]
        public["sections"]["Próximos hitos"] = [
            {"hito":"Confirmar y reconciliar la primera operación natural en demo","criterio":"Deals de entrada y salida de MT5"},
            {"hito":"Revisar el primer entrenamiento prospectivo","criterio":"60 experiencias elegibles"},
            {"hito":"Comparar modelos candidatos","criterio":"Predicciones emparejadas y revisión con 30 experiencias nuevas"},
        ]
    return public
