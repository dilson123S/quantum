use nanojev_geometry::{portfolio::*,validation::*};
#[test]fn exhausted(){assert_eq!(budget(10000.,10000.,50.,0.,false,false),0.)}
#[test]fn displaced(){assert_eq!(budget(10000.,10000.,25.,25.,true,false),0.);assert_eq!(budget(10000.,10000.,25.,25.,true,true),25.)}
#[test]fn restart(){let mut s=Seen::default();assert!(s.admit(100,1,1));let mut t=Seen::restore(s.0.into_iter().collect());assert!(!t.admit(100,1,1));assert!(t.admit(200,1,1))}
#[test]fn duplicate(){let mut s=Seen::default();assert!(s.admit(100,1,-1));assert!(!s.admit(100,1,-1))}
