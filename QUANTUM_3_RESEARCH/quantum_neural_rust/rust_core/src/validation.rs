use pyo3::{exceptions::PyValueError, prelude::*};
pub fn ensure(ok: bool) -> PyResult<()> {
    if ok {
        Ok(())
    } else {
        Err(PyValueError::new_err("shape, scale, order or bounds"))
    }
}
pub fn valid_time(x: i64) -> bool {
    (0..10_000_000_000_000).contains(&x)
}
pub fn ordered(a: &[i64]) -> bool {
    a.is_sorted() && a.iter().all(|&x| valid_time(x))
}
