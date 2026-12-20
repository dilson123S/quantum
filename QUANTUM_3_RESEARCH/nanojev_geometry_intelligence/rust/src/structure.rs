use crate::{financial_types::Bar,pivots::*};
pub fn trend(h:[f64;2],l:[f64;2])->i8{
 if h[0]>h[1] && l[0]>l[1]{1}else if h[0]<h[1] && l[0]<l[1]{-1}else{0}
}
#[derive(Default,Debug,Clone,Copy)]
pub struct State{pub pierce:bool,pub broken:bool,pub recovered:bool,pub retest:bool,pub last_break:i64,pub touches:i64,pub last_touch:i64}
pub fn events(v:&[Bar],level:f64,s:f64,available:i64)->State{
 let mut st=State::default();
 for b in &v[v.partition_point(|b|b.t<=available)..]{
 let m=0.05*b.atr;
 let touch=b.l<=level && b.h>=level;
 if touch{st.touches+=1;st.last_touch=b.t;if st.broken{st.retest=true}}
 if !st.broken && (b.c-level)*s>m {st.broken=true;st.last_break=b.t;}
 else if st.broken && (b.c-level)*s< -m{st.recovered=true;st.broken=false;}
 else if !st.broken && (if s>0.{b.h-level}else{level-b.l})>0.{st.pierce=true}
 }st
}
pub fn direction(p:&[Pivot])->i8{trend(pair(p,true),pair(p,false))}
