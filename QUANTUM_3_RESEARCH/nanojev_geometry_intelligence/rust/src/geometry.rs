pub fn buffer(atr:f64,spread90:f64)->f64{2_f64.max(spread90).max(atr*0.10)}
pub fn g0(entry:f64,s:f64,atr:f64)->(f64,f64){let d=atr.round().max(1.);(entry-s*d,entry+s*(d*1.5).round())}
