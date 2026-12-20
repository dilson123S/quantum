pub fn target(entry:f64,s:f64,dist:f64,kind:&str,original:f64,level:f64,atr:f64)->Option<f64>{
 let v=match kind{
 "T0"=>original,"T1"=>entry+s*(dist*1.5).round(),"T2a"=>entry+s*dist,"T2b"=>entry+s*2.*dist,
 "T3"=>s*(s*level-(0.05*atr).max(1.)).floor(),_=>panic!("target")};
 if (v-entry)*s>0.{Some(v)}else{None}
}
