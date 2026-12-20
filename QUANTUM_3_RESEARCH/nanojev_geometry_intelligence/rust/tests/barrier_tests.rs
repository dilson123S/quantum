use nanojev_geometry::{financial_types::*,barrier_engine::*};
fn case(p:&[f64])->Outcome{let q:Vec<_>=p.iter().enumerate().map(|(i,&b)|Q{b,a:b+1.,t:i as i64+1}).collect();resolve(&q,0,100.,1.,90.,115.,60001)}
#[test]fn gap(){assert_eq!(case(&[99.,82.]).exit,82.)}
#[test]fn tp_first(){assert_eq!(case(&[99.,117.,88.]).reason,2)}
#[test]fn sl_first(){assert_eq!(case(&[99.,90.,117.]).reason,1)}
#[test]fn censor(){assert_eq!(case(&[99.,101.,100.]).reason,0)}
#[test]fn finance_overnight(){assert_eq!(finance(700000.,2,10.),1400.)}
#[test]fn hole(){let q=[Q{t:1,b:99.,a:100.},Q{t:60002,b:115.,a:116.}];assert_eq!(resolve(&q,0,100.,1.,90.,115.,30000).reason,0)}
#[test]fn sale_ask(){let q=[Q{t:1,b:99.,a:100.},Q{t:12,b:108.,a:111.}];assert_eq!(resolve(&q,0,99.,-1.,110.,90.,30000).exit,111.)}
