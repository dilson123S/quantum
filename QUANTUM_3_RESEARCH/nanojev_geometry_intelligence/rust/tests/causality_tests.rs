use nanojev_geometry::{pivots::*,financial_types::*,geometry::*};
fn bar(k:i64,h:f64)->Bar{Bar{t:k*300000,h,l:1.,o:2.,c:h-0.1,atr:1.}}
#[test]fn no_future_pivot(){let b=[bar(1,2.),bar(2,3.),bar(3,5.),bar(4,4.),bar(5,3.)];let p=detect(&b,2);assert!(confirmed(&p,1200000).is_empty())}
#[test]fn confirmation(){let b=[bar(1,2.),bar(2,3.),bar(3,5.),bar(4,4.),bar(5,3.)];let p=detect(&b,2);assert_eq!(p[0].confirmed-p[0].t,600000)}
#[test]fn future_mutation(){
 fn state(q:&[Q])->(Vec<(i64,u64)>,f64,(f64,f64)){
 let b:Vec<_>=q.iter().map(|x|bar(x.t,x.a)).collect();let p=detect(&b,2);let a=&b[..b.partition_point(|x|x.t<=1500000)];
 (confirmed(&p,1500000).iter().map(|x|(x.t,x.price.to_bits())).collect(),a[4].c,g0(a[4].c,-1.,a[4].atr))}
 let mut q:Vec<_>=[2.,3.,5.,4.,3.,7.,4.,2.,3.,9.].iter().enumerate().map(|(i,&x)|Q{t:i as i64+1,a:x,b:x-0.2}).collect();
 let before=state(&q);for x in &mut q[5..]{x.a*=1000.;x.b*=1000.}assert_eq!(before,state(&q));}
