"""Publish paired annual replay metrics using identical weekly block draws for each book."""
import json

import numpy as np
import pandas as pd

from capital_lab import statistics as stats
from .replay import CAP, OUT


def publish():
    archived = pd.read_csv(CAP / "trades.csv")
    history = pd.read_csv(CAP / "portfolio_statistics.csv")
    indices = stats.sample_indices()
    comparison, frequency, quarters = [], [], []
    for cost in (1, 1.5, 2):
        frames, metadata = [], []
        for tag in ("RCDE", "E", "F"):
            frame = pd.read_pickle(OUT / f"cash_{cost:g}_{tag}.pkl")
            frames.append(frame[frame["mode"] != "E"] if tag == "RCDE" else frame)
            records = json.loads((OUT / f"metrics_{cost:g}_{tag}.json").read_text())
            metadata.extend(r for r in records if tag != "RCDE" or r["mode"] != "E")
        trades, meta = pd.concat(frames), pd.DataFrame(metadata)
        for capital, group in trades.groupby("capital"):
            base = archived[(archived.cost == cost) & (archived.capital == capital)]
            bounds = history[(history.cost == cost) & (history.capital == capital)]
            previous = None
            for mode in "ABCDEF":
                if mode in "AB":
                    floor = "operativo" if mode == "A" else "broker"
                    rows = base[(base.profile == "actual") & (base.floor == floor)]
                    risk = bounds[(bounds.profile == "actual") & (bounds.floor == floor)].iloc[0]
                else:
                    rows = group[(group["mode"] == mode) & (group.cap == 1000000)]
                    risk = meta[(meta.capital == capital) & (meta["mode"] == mode) & (meta.cap == 1000000)].iloc[0]
                if mode == "A":
                    previous = baseline = rows
                assert not rows.duplicated(stats.IDS).any()
                mc = stats.drawdowns(indices, stats.day_vectors(rows), capital)
                if mode == "A":
                    ref_mc = mc[:, 0]
                pnl = rows.net
                comparison.append(dict(capital=capital,cost=cost,mode=mode,trades=len(rows),
                    wins=(pnl>0).sum(),losses=(pnl<0).sum(),net_usd=pnl.sum(),cost_usd=(rows.gross-pnl).sum(),
                    delta_usd=pnl.sum()-previous.net.sum(),delta_vs_a=pnl.sum()-baseline.net.sum(),
                    dd_pct=risk.dd_pct,max_exposure_pct=risk.max_exposure_pct,frequency=len(rows)/stats.DAYS,
                    pf=pnl.clip(lower=0).sum()/-pnl.clip(upper=0).sum(),expectancy_r=rows.r.mean(),
                    loss_streak=stats.losing_streak(rows),**stats.align_stats(rows,previous),
                    **stats.mc_summary(mc,ref_mc)))
                for quarter, block in rows.groupby(pd.to_datetime(rows.exit_ms,unit="ms").dt.to_period("Q")):
                    quarters.append(dict(cost=cost,capital=capital,mode=mode,quarter=str(quarter),trades=len(block),net_usd=block.net.sum()))
                previous = rows
            original = bounds[(bounds.profile=="dinamico") & (bounds.floor=="broker")].iloc[0]
            replicated = group[group["mode"]=="R"]
            assert len(replicated)==original.trades and abs(replicated.net.sum()-original.net_usd)<.001
            prev = None
            for cap, rows in group[group["mode"]=="E"].groupby("cap"):
                total = rows.net.sum()
                charges = (rows.gross-rows.net).sum()
                frequency.append(dict(cost=cost,capital=capital,cap=cap,trades=len(rows),frequency=len(rows)/stats.DAYS,
                    net_usd=total,cost_usd=charges,delta_usd=total-prev[0] if prev else None,
                    delta_cost_usd=charges-prev[1] if prev else None))
                prev = total,charges
    for name,data in (("comparison",comparison),("frequency",frequency),("quarters",quarters)):
        pd.DataFrame(data).to_csv(OUT / (name+".csv"),index=False)


if __name__ == "__main__":
    publish()
