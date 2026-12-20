use crate::{
    barriers::{resolve, Row},
    ticks::Tape,
    validation::*,
};
use numpy::{PyReadonlyArray1, PyReadonlyArray2};
use pyo3::prelude::*;
use rayon::prelude::*;
fn batch(
    py: Python<'_>,
    t: PyReadonlyArray1<i64>,
    b: PyReadonlyArray1<i64>,
    a: PyReadonlyArray1<i64>,
    jobs: PyReadonlyArray2<f64>,
    extra: bool,
) -> PyResult<Vec<Row>> {
    let q = Tape {
        t: t.as_slice()?,
        b: b.as_slice()?,
        a: a.as_slice()?,
    };
    ensure(jobs.as_array().ncols() == 15)?;
    let r = jobs.as_slice()?;
    py.allow_threads(|| {
        ensure(
            q.valid()
                && r.chunks_exact(15).all(|x| {
                    x.iter().all(|v| v.is_finite() && v.abs() < 1e13)
                        && x[0] >= 0.
                        && x[1].abs() == 1.
                        && x[4] > x[0]
                        && x[5..].iter().all(|v| *v >= 0.)
                        && x[9] <= 1.
                        && x[10] <= 1e9
                        && x[12].fract() == 0.
                }),
        )?;
        Ok(r.par_chunks_exact(15)
            .map(|x| resolve(&q, x, extra))
            .collect())
    })
}
#[pyfunction]
pub fn resolve_barriers(
    py: Python<'_>,
    t: PyReadonlyArray1<i64>,
    b: PyReadonlyArray1<i64>,
    a: PyReadonlyArray1<i64>,
    jobs: PyReadonlyArray2<f64>,
) -> PyResult<Vec<Row>> {
    batch(py, t, b, a, jobs, false)
}
#[pyfunction]
pub fn generate_experiences(
    py: Python<'_>,
    t: PyReadonlyArray1<i64>,
    b: PyReadonlyArray1<i64>,
    a: PyReadonlyArray1<i64>,
    jobs: PyReadonlyArray2<f64>,
) -> PyResult<Vec<Row>> {
    batch(py, t, b, a, jobs, true)
}
