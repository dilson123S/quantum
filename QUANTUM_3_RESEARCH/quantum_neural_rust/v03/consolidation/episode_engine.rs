//! Ex-post audit only. All timestamps UTC ms. This binary is not linked to inference.
use std::io::{self,Read,Write};
use std::collections::BTreeMap;
const H:i64=3600000;
#[derive(Clone,Copy,Debug)]
struct Row {id:i64, decision:i64, start:i64, end:i64, asset:i64, side:i64, session:i64, horizon:i64}
#[derive(Default)]
struct Times{beg:Vec<i64>,end:Vec<i64>}
impl Times {
 fn push(&mut self,r:&Row){self.beg.push(r.start);self.end.push(r.end)}
 fn sort(&mut self){self.beg.sort_unstable();self.end.sort_unstable()}
 fn overlaps(&self,r:&Row)->usize{
  self.beg.partition_point(|&t|t<r.end)-self.end.partition_point(|&t|t<=r.start)
 }
}
#[derive(Default)]
struct Episode{n:i64,last:i64}
impl Episode{
 fn append(&mut self,r:&Row)->i64{
  if r.start>=self.last {self.n+=1;}
  self.last=self.last.max(r.end);
  self.n
 }
}
fn weight(n:usize)->f64{assert!(n>0);1./n as f64}
fn run(mut rows:Vec<Row>,mut out:impl Write){
 let mut assets:[Times;4]=Default::default();
 let mut all=Times::default();let mut us=Times::default();
 let mut blocks=BTreeMap::new();
 for r in &rows{
  assert!(r.decision>0 && r.start>=r.decision && r.start<r.end && r.side.abs()==1 && (0..4).contains(&r.asset));
  all.push(r);assets[r.asset as usize].push(r);if r.asset>0{us.push(r);}
  *blocks.entry(r.decision/H).or_insert(0usize)+=1;
 }
 all.sort();us.sort();for a in &mut assets{a.sort()}
 let mut same:[Episode;4]=Default::default();let mut group=Episode::default();let mut indices=Episode::default();
 rows.sort_by_key(|r|(r.start,r.id,r.side));
 writeln!(out,"id,decision_ms,entry_ms,end_excl_ms,sym,side,session,horizon_min,block60,block_n,weight,overlap,overlap_same,overlap_other_us,episode,episode_asset,episode_us").unwrap();
 for r in &rows{
  let j=r.asset as usize;let b=r.decision/H;let n=blocks[&b];
  let a=assets[j].overlaps(r);
  let (related,iu)=if j==0{(0,0)}else{(us.overlaps(r)-a,indices.append(r))};
  let ep=group.append(r);let ia=same[j].append(r);
  writeln!(out,"{},{},{},{},{},{},{},{},{},{},{:.15},{},{},{},{},{},{}",r.id,r.decision,r.start,r.end,r.asset,r.side,r.session,r.horizon,b,n,weight(n),all.overlaps(r)-1,a-1,related,ep,ia,iu).unwrap();
 }
}
fn main(){
 let mut s=String::new();io::stdin().read_to_string(&mut s).unwrap();
 let rows=s.lines().map(|ln|{
  let a=ln.split(',').map(|k|k.parse::<i64>().unwrap()).collect::<Vec<_>>();assert_eq!(a.len(),8);
  Row{id:a[0],decision:a[1],start:a[2],end:a[3],asset:a[4],side:a[5],session:a[6],horizon:a[7]}
 }).collect();
 run(rows,io::BufWriter::new(io::stdout().lock()))
}
#[cfg(test)]
mod tests{
 use super::*;
 fn r(a:i64,b:i64,x:i64)->Row{Row{id:a,decision:a,start:a,end:b,asset:x,side:1,session:2,horizon:60}}
 #[test]fn transitive(){let mut e=Episode::default();for (a,b,n) in [(1,10,1),(2,4,1),(8,13,1),(12,14,1),(14,18,2)]{assert_eq!(e.append(&r(a,b,0)),n);}}
 #[test]fn pairs(){let mut z=vec![];run(vec![r(2,9,1),r(4,6,2),r(6,7,0)],&mut z);
 let s=String::from_utf8(z).unwrap();let mut data=s.lines().skip(1).map(|v|v.split(',').collect::<Vec<_>>());
 let u=data.next().unwrap();assert_eq!(&u[11..14],&["2","0","1"]);assert_eq!(data.next().unwrap()[11],"1");assert_eq!(data.next().unwrap()[13],"0");}
 #[test]fn brute_force(){let mut t=Times::default();let v:Vec<_>=(1..145).map(|x|r(x,x+1+x%17,x%4)).collect();for a in &v{t.push(a)}t.sort();for a in &v{assert_eq!(t.overlaps(a),v.iter().filter(|b|b.start<a.end&&a.start<b.end).count())}}
 #[test]fn mass(){for k in 1..101{assert!((weight(k)*k as f64-1.).abs()<1e-12)}}
 #[test]#[should_panic]fn invalid(){run(vec![r(2,2,0)],vec![])}
}
