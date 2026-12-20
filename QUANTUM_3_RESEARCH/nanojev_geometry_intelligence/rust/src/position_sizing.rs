pub fn size(cap:f64,free:f64,unit:f64,step:f64,maximum:f64,loss:f64,price:f64,lev:f64)->f64{
 if !loss.is_finite()||loss<=0.||price<=0.||cap<=0.||free<=0.{return 0.}
 let raw=(cap/(loss*unit)).min(free*lev/(price*unit)).min(maximum);
 let q=(raw/step+1e-10).floor()*step;
 assert!(q*unit*loss<=cap+1e-6 && q*unit*price<=free*lev+1e-6);
 (q*1e8).round()/1e8
}
