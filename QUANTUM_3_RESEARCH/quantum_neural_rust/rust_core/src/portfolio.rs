use crate::{types::*, validation::*};
use numpy::PyReadonlyArray2;
use pyo3::prelude::*;
#[derive(Clone, Copy)]
struct Open {
    i: usize,
    sym: i64,
    fill: f64,
    exit: f64,
    net: f64,
    risk: f64,
    margin: f64,
    unit: f64,
}
// rows sorted by request. columns: request, fill time, exit time, symbol, entry, SL, fee, net ticks,
// contract, minimum, step, max, leverage, mark of this instrument at the fill time of each row (separate matrix)
#[pyfunction]
pub fn simulate_portfolio(
    py: Python<'_>,
    jobs: PyReadonlyArray2<f64>,
    marks: PyReadonlyArray2<f64>,
) -> PyResult<Vec<[f64; 10]>> {
    let j = jobs.as_array();
    let m = marks.as_array();
    ensure(j.ncols() == 13 && m.ncols() == 8 && j.nrows() == m.nrows())?;
    py.allow_threads(|| {
        let mut active: Vec<Open> = vec![];
        let mut cash = 10000.;
        let mut out = Vec::new();
        let mut prev = 0.;
        for (i, x) in j.rows().into_iter().enumerate() {
            ensure(
                x.iter().all(|v| v.is_finite() && v.abs() < 1e13)
                    && x[0] >= prev
                    && x[1] >= x[0]
                    && x[2] >= x[1]
                    && x[3].fract() == 0.
                    && (0.0..4.0).contains(&x[3])
                    && x[4] > 0.
                    && x[5] > 0.
                    && x[6] >= 0.
                    && x[8] > 0.
                    && x[9] > 0.
                    && x[10] > 0.
                    && x[11] >= x[9]
                    && x[12] > 0.,
            )?;
            prev = x[0];
            let sym = x[3] as i64;
            active.retain(|r| {
                if r.exit <= x[0] {
                    cash += r.net;
                    false
                } else {
                    true
                }
            });
            let mut row = [0.; 10];
            row[1] = cash;
            let mut reject = |code: f64| {
                row[0] = code;
                out.push(row)
            };
            if active.iter().any(|r| r.fill > x[1]) {
                reject(-1.);
                continue;
            }
            if active.iter().any(|r| r.sym == sym) {
                reject(-2.);
                continue;
            }
            if active.len() >= 2 {
                reject(-3.);
                continue;
            }
            let mut eq = cash;
            let (mut risk, mut us, mut margin) = (0., 0., 0.);
            for r in &active {
                let p = j.row(r.i);
                let mark = m[[i, 2 * r.sym as usize + usize::from(p[4] < p[5])]];
                ensure(mark.is_finite())?;
                eq += if r.exit <= x[1] {
                    r.net
                } else {
                    r.unit * ((mark - p[4]) * (p[4] - p[5]).signum() - p[6])
                };
                risk += r.risk;
                if r.sym != 0 {
                    us += r.risk
                }
                margin += r.margin;
            }
            let base = MoneyUsd(eq.min(cash));
            // Revalue inherited US exposure also when the new asset is gold.
            if us > base.0 * 0.0025 + 1e-9 {
                reject(-4.);
                continue;
            }
            let mut budget = base
                .budget(RiskFraction(0.0025))
                .0
                .min(base.0 * 0.005 - risk);
            if sym != 0 {
                budget = budget.min(base.0 * 0.0025 - us)
            }
            let contract = ContractSize(x[8]);
            let unit = PriceDistance(1).usd(contract, LotSize(1.)).0;
            let one = ((x[4] - x[5]).abs() + x[6]) * unit;
            let mm = x[4] * unit / x[12];
            ensure(one > 0.)?;
            if budget + 1e-9 < x[9] * one {
                reject(-4.);
                continue;
            }
            if eq - margin + 1e-9 < x[9] * mm {
                reject(-5.);
                continue;
            }
            let qty =
                ((x[11].min(budget / one).min((eq - margin) / mm) + 1e-10) / x[10]).floor() * x[10];
            let qty = (qty * 1e8).round() / 1e8;
            if qty < x[9] {
                reject(-4.);
                continue;
            }
            let o = Open {
                i,
                sym,
                fill: x[1],
                exit: x[2],
                net: x[7] * (qty * unit),
                risk: one * qty,
                margin: mm * qty,
                unit: unit * qty,
            };
            ensure(o.risk <= budget + 1e-7)?;
            active.push(o);
            out.push([
                1.,
                cash,
                eq,
                qty,
                o.risk,
                o.margin,
                o.net,
                risk + o.risk,
                us + if sym == 0 { 0. } else { o.risk },
                base.0,
            ]);
        }
        Ok(out)
    })
}
