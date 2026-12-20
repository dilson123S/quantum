use crate::{financial_types::Q,MIN};
pub fn post(q:&[Q],from:usize,until:i64,s:f64,px:f64,tp:f64)->(i64,i64,f64,i32){
 let mut prev=q[from].t;let mut tp_at=0;let mut be=0;let mut adv=(px-q[from].exit(s))*s;
 for x in &q[from+1..]{
 if x.t-prev>MIN{break}
 if x.t<=until{
 prev=x.t;let v=x.exit(s);
 if tp_at==0{adv=adv.max((px-v)*s);if (v-tp)*s>=0.{tp_at=x.t}}
 if be==0 && (v-px)*s>=0.{be=x.t}
 }
 if x.t>=until{return (tp_at,be,adv,1)}
 }(tp_at,be,adv,0)
}
