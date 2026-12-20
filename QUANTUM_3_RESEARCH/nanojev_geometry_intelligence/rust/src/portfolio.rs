pub fn budget(cash:f64,equity:f64,used:f64,indices:f64,us:bool,b:bool)->f64{
 let m=cash.min(equity);let mut x=(0.0025*m).min(m*if b{0.01}else{0.005}-used);
 if us{x=x.min(m*if b{0.005}else{0.0025}-indices)}x.max(0.)
}
