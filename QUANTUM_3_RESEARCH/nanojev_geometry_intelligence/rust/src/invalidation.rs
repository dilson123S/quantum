use crate::pivots::Pivot;
pub fn last(p:&[Pivot],px:f64,s:f64)->Option<f64>{
 p.iter().rev().find(|x|x.high==(s<0.) && s*(px-x.price)>0.).map(|x|x.price)
}
pub fn structural(level:f64,entry:f64,s:f64,buffer:f64,atr:f64,floor:f64)->Result<f64,&'static str>{
 if !level.is_finite(){return Err("missing_level")}
 if (entry-level)*s<=0.{return Err("wrong_side")}
 let stop=s*((s*level-buffer).floor());
 let d=((entry-stop)*s).max(floor);
 if d<0.75*atr{return Err("under075")} if d>3.*atr{return Err("over3")}
 Ok(entry-s*d)
}
