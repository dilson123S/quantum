use nanojev_geometry::{structure::*,pivots::*,financial_types::*};
fn bar(t:i64,h:f64,l:f64,c:f64)->Bar{Bar{t,h,l,c,atr:1.,o:2.}}
#[test]fn equal_high(){assert!(!detect(&[bar(1,4.,1.,3.),bar(2,5.,0.,4.),bar(3,5.,2.,3.)],1).iter().any(|x|x.high))}
#[test]fn equal_low(){assert!(!detect(&[bar(1,4.,1.,3.),bar(2,5.,1.,4.),bar(3,4.,2.,3.)],1).iter().any(|x|!x.high))}
#[test]fn bull(){assert_eq!(trend([5.,4.],[2.,1.]),1)}
#[test]fn bear(){assert_eq!(trend([5.,6.],[2.,3.]),-1)}
#[test]fn mixed(){assert_eq!(trend([5.,4.],[2.,3.]),0)}
#[test]fn break_close(){assert!(events(&[bar(3,5.,2.,4.1)],4.,1.,2).broken)}
#[test]fn wick(){let s=events(&[bar(3,5.,2.,4.01)],4.,1.,2);assert!(s.pierce&&!s.broken)}
#[test]fn recovery(){let s=events(&[bar(3,5.,2.,4.2),bar(4,5.,2.,3.)],4.,1.,2);assert!(s.recovered&&s.retest&&!s.broken)}
