use proptest::prelude::*;
use quantum_rust_core::{barriers::resolve, ticks::Tape, types::*};
proptest! {
 #[test] fn roundtrip(p in 1i64..100000000,delta in 0i64..1000000){
  let x=PriceTicks(p);prop_assert_eq!(x.shifted(PriceDistance(delta)).unwrap().shifted(PriceDistance(-delta)),Some(x));
 }
 #[test] fn moves(side in prop_oneof![Just(1i64),Just(-1)],dd in 4i64..200) {
  let entry=1000;let price=entry+side*dd;let b=if side==1{[998,price,998]}else{[1000,price-2,1000]};
  let a=b.map(|v|v+2);let t=[1000,2000,3000];let q=Tape{t:&t,b:&b,a:&a};
  let x=resolve(&q,&[0.,side as f64,(entry-20*side)as f64,price as f64,3000.,1.,1000.,0.,0.,0.,0.,0.,0.,0.,0.],false);
  prop_assert_eq!(x[0],2.);prop_assert_eq!(x[14],(dd-1) as f64/20.);
 }
}
#[test]
fn overflow() {
    assert!(PriceTicks(i64::MAX).shifted(PriceDistance(1)).is_none());
}
#[test]
fn time_order() {
    let q = Tape {
        t: &[2, 1],
        b: &[99, 99],
        a: &[102, 102],
    };
    assert!(!q.valid());
}
