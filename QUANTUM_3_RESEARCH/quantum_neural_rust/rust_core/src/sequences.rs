use crate::validation::ensure;
use numpy::{ndarray::Array3, IntoPyArray, PyArray3, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::prelude::*;
#[pyfunction]
pub fn build_sequences<'p>(
    py: Python<'p>,
    features: PyReadonlyArray2<f32>,
    last: PyReadonlyArray1<i64>,
    n: usize,
) -> PyResult<Bound<'p, PyArray3<f32>>> {
    let m = features.as_array();
    let k = m.ncols();
    let f = features.as_slice()?;
    let ix = last.as_slice()?;
    ensure(
        n > 0
            && n <= m.nrows()
            && ix
                .iter()
                .all(|&i| i >= n as i64 - 1 && i < m.nrows() as i64)
            && ix.len().checked_mul(k * n).is_some_and(|x| x <= 80000000),
    )?;
    let v = py.allow_threads(|| {
        let mut v = Vec::with_capacity(ix.len() * n * k);
        for &i in ix {
            let end = (i as usize + 1) * k;
            v.extend_from_slice(&f[end - n * k..end]);
        }
        v
    });
    Ok(Array3::from_shape_vec((ix.len(), n, k), v)
        .unwrap()
        .into_pyarray(py))
}
