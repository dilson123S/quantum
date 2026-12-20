use crate::types::*;
pub fn net(s: i64, p: PriceTicks, x: PriceTicks, c: f64, r: PriceDistance) -> NormalizedReturn {
    NormalizedReturn(((s * (x.0 - p.0)) as f64 - c) / r.0 as f64)
}
