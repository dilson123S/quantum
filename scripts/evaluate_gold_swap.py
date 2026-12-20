"""Estimate sensitivity to current MT5 swap terms from saved gold trades."""
import argparse
import json
from pathlib import Path

import pandas as pd


def estimate(root: Path):
    snapshot = json.loads((root / "swap_snapshot.json").read_text())
    spec = json.loads((root / "instrument.json").read_text())
    if snapshot["swap_mode"] != 1 or snapshot["currency"] != "USD":
        raise ValueError("The calculation needs point-based swap and USD account results")
    dollars_per_point = spec["point"] * spec["tick_value"] / spec["tick_size"]
    daily_bars = pd.read_csv(root / "D1.csv", parse_dates=["time"])["time"]
    if not (daily_bars.dt.hour == 0).all():
        raise ValueError("Check UTC rollover assumptions against the D1 export")

    def summarize(path):
        if path.stat().st_size <= 2:
            return {"rollovers": 0, "net_usd_after_swap_range": [0, 0]}
        trades = pd.read_csv(path, parse_dates=["entry_time", "exit_time"])
        lower = upper = 0.0
        crossings = 0
        for trade in trades.itertuples():
            rate = snapshot["long_points" if trade.direction == "BUY" else "short_points"]
            # Estimate broker midnight from the D1 boundary. A weekday's
            # overnight change is charged at the following midnight.
            midnight = trade.entry_time.normalize() + pd.Timedelta(days=1)
            for rollover in pd.date_range(midnight, trade.exit_time, freq="D", inclusive="left"):
                day_mql = rollover.weekday()
                if day_mql == 0 or day_mql == 6:
                    continue
                crossings += 1
                multiplier = 3 if day_mql == snapshot["triple_rollover_day_mql"] else 1
                amounts = [rate * dollars_per_point * multiplier * v for v in (trade.volume, trade.initial_volume)]
                lower += min(amounts)
                upper += max(amounts)
        pnl = trades["profit_money"].sum()
        return {
            "rollovers": crossings,
            "swap_usd_range": [round(lower, 2), round(upper, 2)],
            "net_usd_after_swap_range": [round(float(pnl + lower), 2), round(float(pnl + upper), 2)],
        }

    return {
        "method": "Post-replay sensitivity using current rates and UTC midnight proxy. "
                  "Volume ranges from remaining lots to original lots. Historical rates and sizing feedback are absent.",
        "snapshot": snapshot,
        "results": {path.stem: summarize(path) for path in sorted(root.glob("*_trades.csv"))},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    output = json.dumps(estimate(args.root), indent=2)
    (args.root / "swap_sensitivity.json").write_text(output + "\n", encoding="utf-8")
    print(output)
