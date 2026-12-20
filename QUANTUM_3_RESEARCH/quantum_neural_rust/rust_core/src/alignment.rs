use crate::validation::*;
use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
#[pyfunction]
pub fn asof(t: PyReadonlyArray1<i64>, x: PyReadonlyArray1<i64>) -> PyResult<Vec<i64>> {
    let q = t.as_slice()?;
    ensure(ordered(q))?;
    Ok(x.as_slice()?
        .iter()
        .map(|v| q.partition_point(|y| y <= v) as i64 - 1)
        .collect())
}
