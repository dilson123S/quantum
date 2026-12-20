use std::collections::BTreeSet;
#[derive(Default)]
pub struct Seen(pub BTreeSet<(i64,usize,i8)>);
impl Seen{
 pub fn admit(&mut self,t:i64,j:usize,s:i8)->bool{self.0.insert((t,j,s))}
 pub fn restore(ids:Vec<(i64,usize,i8)>)->Self{Self(ids.into_iter().collect())}
}
