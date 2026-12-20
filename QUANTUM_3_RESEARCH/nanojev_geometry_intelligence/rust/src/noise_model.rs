use crate::{financial_types::Q,MIN};
pub fn adverse(q:&[Q],ix:usize,t:i64,s:f64,atr:f64)->f64{
 let p=q[ix].entry(s);let mut v=0_f64;let mut prev=q[ix].t;
 for r in &q[ix..]{if r.t-prev>MIN{return f64::NAN}prev=r.t;v=v.max(s*(p-r.exit(s)));if r.t>=t+15*MIN{return v/atr}}
 f64::NAN
}
