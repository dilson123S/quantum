use crate::financial_types::Bar;
#[derive(Clone,Copy,Default,Debug)]
pub struct Pivot{pub price:f64,pub t:i64,pub confirmed:i64,pub high:bool,pub prom:f64,pub index:usize}
pub fn detect(b:&[Bar],r:usize)->Vec<Pivot>{
 assert!(r>0);let mut p=vec![];
 for k in 2*r..b.len(){
 let i=k-r;let v=b[i];
 for high in [false,true] {
 let price=if high{v.h}else{v.l};
 let gap=(k-2*r..=k).filter(|&q|i!=q).map(|q|if high{price-b[q].h}else{b[q].l-price}).fold(f64::INFINITY,f64::min);
 if gap>0. {p.push(Pivot{price,t:v.t,confirmed:b[k].t,high,prom:gap/v.atr,index:i})}
 }
 }p
}
pub fn confirmed(p:&[Pivot],t:i64)->&[Pivot]{&p[..p.partition_point(|r|r.confirmed<=t)]}
pub fn pair(p:&[Pivot],high:bool)->[f64;2]{
 let mut z=p.iter().rev().filter(|r|r.high==high);
 [z.next().map_or(f64::NAN,|x|x.price),z.next().map_or(f64::NAN,|x|x.price)]
}
