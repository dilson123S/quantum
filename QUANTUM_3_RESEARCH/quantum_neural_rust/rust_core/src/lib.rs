pub mod alignment;
pub mod barriers;
pub mod bars;
pub mod costs;
pub mod execution;
pub mod features;
pub mod labels;
pub mod portfolio;
pub mod sequences;
pub mod ticks;
pub mod types;
pub mod validation;
use pyo3::prelude::*;
#[pymodule]
fn quantum_rust_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(bars::build_bars, m)?)?;
    m.add_function(wrap_pyfunction!(sequences::build_sequences, m)?)?;
    m.add_function(wrap_pyfunction!(alignment::asof, m)?)?;
    m.add_function(wrap_pyfunction!(features::atr, m)?)?;
    m.add_function(wrap_pyfunction!(execution::resolve_barriers, m)?)?;
    m.add_function(wrap_pyfunction!(execution::generate_experiences, m)?)?;
    m.add_function(wrap_pyfunction!(portfolio::simulate_portfolio, m)?)?;
    Ok(())
}
