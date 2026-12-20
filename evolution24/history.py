"""Reconstruct auditable historical observations once, independently of model fitting."""
from pathlib import Path
import json
import pandas as pd
from evolution21.data import OUT as INPUT
from evolution23.exit_selector import CORE
from .trajectories import NASDAQ, row_context, reconstruct

OUT = Path(__file__).resolve().parent / "results"


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    source = pd.read_pickle(INPUT / "candidates.pkl").query("arm in @CORE")
    entries, snaps, cases = [], [], []
    for row in source.sort_values(["symbol","signal_ms","cost"]).itertuples():
        context = row_context(row)
        entry = dict(context, exit_ms=int(row.exit_ms), net_r=row.net/row.unit_risk,
                     stop_hit=int(row.exit_reason=="SL"), target_hit=int(row.exit_reason=="TP"))
        if row.cost==1 or row.arm==NASDAQ:
            states, diagnosis = reconstruct(row,context)
            snaps.extend(states)
            if diagnosis:
                cases.append(diagnosis)
                entry["false_break"] = int(diagnosis["facts"]["price_mfe_r"] < .25 and row.exit_reason=="SL")
        entries.append(entry)
    pd.DataFrame(entries).to_pickle(OUT/"entry_labels.pkl")
    pd.DataFrame(snaps).to_pickle(OUT/"exit_labels.pkl")
    with (OUT/"diagnoses.jsonl").open("w",encoding="utf8") as file:
        for case in cases:
            file.write(json.dumps(case, allow_nan=False, ensure_ascii=False)+"\n")
    print("Entries/snapshots/cases",len(entries),len(snaps),len(cases))


if __name__=="__main__":
    build()
