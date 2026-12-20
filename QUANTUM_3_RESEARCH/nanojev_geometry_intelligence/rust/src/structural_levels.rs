use crate::{financial_types::Bar,structure::*,pivots::*,DAY};
#[derive(Clone,Debug)]
pub struct Level{pub price:f64,pub high:bool,pub k:i64,pub source:&'static str,pub at:i64,pub state:State}
pub fn collect(b:&[Bar],p:&[Pivot],k:i64,r:usize,out:&mut Vec<Level>){
 for high in [false,true]{
 let s=if high{1.}else{-1.};
 for a in p.iter().rev().filter(|x|x.high==high).take(2){
 let state=events(b,a.price,s,a.confirmed);
 out.push(Level{price:a.price,high,k,source:if r==2{"fast"}else{"structural"},at:a.confirmed,state});
 if state.last_break>0 {out.push(Level{price:a.price,high,k,source:"break",at:state.last_break,state})}
 }
 if r!=2{continue}
 let t=b.last().unwrap().t;
 let start=b.partition_point(|z|(z.t-1)/DAY<(t-1)/DAY);
 for (v,source) in [(&b[b.len().saturating_sub(20)..],"rolling20"),(&b[start..],"session_utc")]{
 if v.is_empty()|| (source=="session_utc"&&k!=1){continue}
 let price=if high{v.iter().map(|x|x.h).fold(f64::NEG_INFINITY,f64::max)}else{v.iter().map(|x|x.l).fold(f64::INFINITY,f64::min)};
 out.push(Level{price,high,k,source,at:t,state:State::default()});
 }
 }
}
pub fn group(l:&mut[Level],atr:f64)->Vec<usize>{
 l.sort_by(|a,b|a.price.total_cmp(&b.price));
 let mut left=f64::NEG_INFINITY;let mut ix=0;
 l.iter().map(|v|{if v.price-left>0.10*atr{left=v.price;ix+=1}ix}).collect()
}
