use nanojev_geometry::position_sizing::*;
#[test]fn volume_rounding(){assert_eq!(size(25.,10000.,0.01,0.1,150.,1075.,730119.,400.),2.3)}
#[test]fn min_lot(){assert_eq!(size(25.,10000.,1.,0.01,10.,3000.,480000.,800.),0.)}
#[test]fn margin(){assert_eq!(size(25.,1.,1.,0.01,10.,100.,480000.,800.),0.)}
#[test]fn extreme_spread(){assert_eq!(nanojev_geometry::geometry::buffer(80.,390.),390.);assert!(nanojev_geometry::invalidation::structural(910.,1000.,1.,390.,80.,0.).is_err())}
#[test]fn slippage(){let loss=(732829.-731869.+2.)*0.01*2.6;assert!(loss>24.93755)}
