use crate::validation::*;
use numpy::PyReadonlyArray2;
use pyo3::prelude::*;
#[pyfunction]
pub fn atr(bars: PyReadonlyArray2<f64>) -> PyResult<Vec<f64>> {
    let x = bars.as_array();
    ensure(x.ncols() == 4)?;
    let mut z = 0.;
    let mut prev = 0.;
    let mut out = vec![];
    for (i, r) in x.rows().into_iter().enumerate() {
        if i == 0 {
            prev = r[0]
        }
        let tr = r[1].max(prev) - r[2].min(prev);
        prev = r[3];
        ensure(tr.is_finite() && tr >= 0.)?;
        if i < 14 {
            z += tr;
            if i == 13 {
                z /= 14.
            }
        } else {
            z = (13. * z + tr) / 14.
        }
        out.push(if i < 13 { f64::NAN } else { z });
    }
    Ok(out)
}
