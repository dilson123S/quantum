use crate::financial_types::*;
pub fn wilder(b:&[Bar])->Vec<f64>{
 let mut z=0.;let mut prev=0.;
 b.iter().enumerate().map(|(i,v)|{
 if i==0{prev=v.o}
 let tr=v.h.max(prev)-v.l.min(prev);prev=v.c;
 if i<14{z+=tr;if i==13{z/=14.}}else{z=(13.*z+tr)/14.}
 if i<13{f64::NAN}else{z}
 }).collect()
}
pub fn quant(mut v:Vec<f64>,p:f64)->f64{
 if v.is_empty(){return f64::NAN}
 let ix=((v.len() as f64*p).ceil() as usize).max(1)-1;
 *v.select_nth_unstable_by(ix,|a,b|a.total_cmp(b)).1
}
