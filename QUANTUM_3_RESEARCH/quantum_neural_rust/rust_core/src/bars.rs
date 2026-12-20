use crate::{ticks::Tape, validation::*};
use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
pub fn aggregate(q: &Tape, w: i64) -> Vec<[f64; 10]> {
    let mut out = Vec::new();
    let mut v = Vec::new();
    let mut i = 0;
    while i < q.t.len() {
        let ot = q.t[i] / w * w;
        let end = ot + w;
        let start = i;
        let op = q.b[i] + q.a[i];
        let (mut hi, mut lo, mut ms, mut prev, mut gap) = (op, op, 0, ot, 0);
        v.clear();
        while i < q.t.len() && q.t[i] < end {
            let mid = q.b[i] + q.a[i];
            hi = hi.max(mid);
            lo = lo.min(mid);
            let s = q.a[i] - q.b[i];
            ms = ms.max(s);
            v.push(s);
            gap = gap.max(q.t[i] - prev);
            prev = q.t[i];
            i += 1;
        }
        let n = i - start;
        let (l, m, _) = v.select_nth_unstable(n / 2);
        let med = if n % 2 == 0 {
            (*l.iter().max().unwrap() + *m) as f64 / 2.
        } else {
            *m as f64
        };
        out.push([
            ot as f64,
            end as f64,
            op as f64 / 2.,
            hi as f64 / 2.,
            lo as f64 / 2.,
            (q.b[i - 1] + q.a[i - 1]) as f64 / 2.,
            n as f64,
            med,
            ms as f64,
            (gap.max(end - prev) <= 60000) as i32 as f64,
        ]);
    }
    out
}
#[pyfunction]
pub fn build_bars(
    py: Python<'_>,
    t: PyReadonlyArray1<i64>,
    b: PyReadonlyArray1<i64>,
    a: PyReadonlyArray1<i64>,
    width: i64,
) -> PyResult<Vec<[f64; 10]>> {
    let q = Tape {
        t: t.as_slice()?,
        b: b.as_slice()?,
        a: a.as_slice()?,
    };
    py.allow_threads(|| {
        ensure((1..=86400000).contains(&width) && q.valid())?;
        Ok(aggregate(&q, width))
    })
}
