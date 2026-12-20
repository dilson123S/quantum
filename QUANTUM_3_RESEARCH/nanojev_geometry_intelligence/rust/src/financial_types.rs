include!("native_types.rs");
#[derive(Clone,Copy,Debug,Default)]
pub struct Bar{pub t:i64,pub o:f64,pub h:f64,pub l:f64,pub c:f64,pub atr:f64}
#[derive(Clone,Copy,Debug,Default)]
pub struct Q{pub t:i64,pub b:f64,pub a:f64}
impl Q{
 pub fn entry(self,s:f64)->f64{if s>0.{self.a}else{self.b}}
 pub fn exit(self,s:f64)->f64{self.entry(-s)}
}
pub fn bars(j:usize,k:i64)->Vec<Bar>{
 let b=std::fs::read(format!("scratch/b{j}_{k}.bin")).unwrap();assert_eq!(b.len()%48,0);
 let v:Vec<Bar>=b.chunks_exact(48).map(|p|{
 let f=|i:usize|f64::from_le_bytes(p[i*8..i*8+8].try_into().unwrap());
 Bar{t:f(0) as i64,o:f(1),h:f(2),l:f(3),c:f(4),atr:f(5)}
 }).collect();assert!(v.windows(2).all(|r|r[0].t<r[1].t));v
}
pub fn ticks(j:usize,day:i64)->Vec<Q>{
 if j==4{return std::fs::read("scratch/demo_ticks.bin").unwrap().chunks_exact(24).map(|p|{
 let f=|i:usize|i64::from_le_bytes(p[i*8..i*8+8].try_into().unwrap());
 Q{t:f(0),b:f(1) as f64,a:f(2) as f64}}).collect()}
 let raw=std::fs::read(format!("scratch/tape/{day}.bin")).unwrap();
 raw.chunks_exact(16).filter_map(|p|{
 let i=|n:usize|i32::from_le_bytes(p[4*n..4*n+4].try_into().unwrap()) as i64;
 if i(1)!=j as i64{return None}
 let t=TimestampMillis(day*crate::DAY+i(0));let b=PriceTicks(i(2));let a=PriceTicks(i(3));
 assert!(b.0>0 && a.0>=b.0);Some(Q{t:t.0,b:b.0 as f64,a:a.0 as f64})}).collect()
}
