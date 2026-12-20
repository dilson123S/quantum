from research import data_inventory as d
import sys, types


def original():
    # Reutiliza book.py sin ejecutar el CLI ni permitir escrituras de la consolidación.
    import pandas as pd, numpy as np
    from data.contract_adapter import monetary, margin
    from common import date
    from data.session_calendar import trading
    from common import M, DAY

    m = types.ModuleType("reference_book")
    m.__dict__.update(
        locals(),
        I=d.contracts,
        W=d.C,
        tape=d.ticks,
        ledger=lambda: (
            pd.read_csv(
                d.W.parent / "portabilidad_tanda1_20261215/k0_original.csv",
                float_precision="round_trip",
            )
            .query("modo=='base'")
            .copy()
        ),
    )
    src = (d.C / "book.py").read_text(encoding="utf8")
    assert src.startswith("from run import *")
    exec(compile(src.split("\n", 1)[1], str(d.C / "book.py"), "exec"), m.__dict__)
    x, _, y = m.population()
    return x, y, m.simulate
