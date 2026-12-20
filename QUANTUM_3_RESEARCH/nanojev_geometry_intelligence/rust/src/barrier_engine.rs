use crate::{financial_types::Q,MIN};
#[derive(Debug,Clone,Copy,Default)]
pub struct Outcome{pub reason:i8,pub t:i64,pub exit:f64,pub mfe:f64,pub mae:f64,pub tf:i64,pub ta:i64,pub last:usize}
pub fn resolve(q:&[Q],begin:usize,price:f64,side:f64,sl:f64,tp:f64,end:i64)->Outcome{
 let mut a=Outcome::default();let mut prev=q[begin].t;
 for i in begin..q.len(){
 let v=q[i];if v.t-prev>MIN{break}prev=v.t;
 a.t=v.t;a.last=i;
 let x=v.exit(side);let r=side*(x-price);
 if r>a.mfe{a.mfe=r;a.tf=v.t}if -r>a.mae{a.mae= -r;a.ta=v.t}
 a.reason=if (x-sl)*side<=0.{1}else if (x-tp)*side>=0.{2}else if v.t>=end{3}else{continue};
 a.exit=if a.reason==2{tp}else{x};break
 }a
}
pub fn finance(entry:f64,nights:i64,bps:f64)->f64{entry*nights as f64*bps/10000.}
