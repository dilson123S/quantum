from pathlib import Path
import json, csv

V = Path(__file__).resolve().parent
R = V / "results"


def load(k):
    with (R / (k + ".csv")).open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


keys = "portfolio_comparison economic_calibration frequency_distribution coverage_sensitivity daily_frequency paired_summary transport_results common_cap".split()
data = {k: load(k) for k in keys}
data["daily_frequency"] = [
    {k: g[k] for k in ["system", "date", "net", "n", "floating_to_high"]}
    for g in data["daily_frequency"]
]
html = (
    (V / "page.in")
    .read_text("utf8")
    .replace(
        "__PAYLOAD__",
        json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace(
            "</", "<\\/"
        ),
    )
)
(R / "Quantum_Neural_Rust_V02.html").write_text(html, "utf8")
