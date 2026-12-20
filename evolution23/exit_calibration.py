"""Summarize prospective-style fold forecasts on the reused opportunity archive."""
import json

import pandas as pd

from .exit_selector import OUT, select


def main():
    pairs = pd.read_pickle(OUT/"exit_pairs.pkl")
    folds = json.loads((OUT/"exit_folds.json").read_text())
    rows = []
    for row in pairs[(pairs.cost==1)&(pairs.fold>0)].itertuples():
        model = folds[str(row.fold)]
        assert model["cutoff_ms"] <= row.signal_ms
        assert all(a["latest_label_ms"]<model["cutoff_ms"] for a in model["arms"].values())
        policy, predicted = select(model,row.arm,row.vector)
        rows.append(dict(arm=row.arm,symbol=row.symbol,signal_ms=row.signal_ms,fold=row.fold,
                         policy=policy,model_version=model["version"],predicted_r=predicted,
                         realized_r=getattr(row,policy)))
    f=pd.DataFrame(rows)
    f.to_csv(OUT/"exit_forecasts.csv.gz",index=False)
    report=f.groupby(["fold","policy"]).agg(n=("realized_r","size"),expected_delta_r=("predicted_r","mean"),
                                            realized_delta_r=("realized_r","mean")).reset_index()
    report.to_csv(OUT/"exit_calibration.csv",index=False)


if __name__=="__main__":
    main()
