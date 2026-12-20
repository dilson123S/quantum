pub mod types {include!("../vendor/types.rs");}
use types::*;
pub const FRAME:i64=300_000;
pub type Why=&'static str;
pub mod market_clock {
 use super::*;
 pub fn timely(t:i64,available:i64,sealed:i64,commit:i64,seen:i64)->bool{
   t>0 && t%FRAME==0 && t<=available && available<=sealed && sealed<=commit && commit<=seen && seen-t<1000
 }
}
pub mod integrity_validator {
 use super::*;
 #[derive(Debug,Copy,Clone)]
 pub struct Account {
  pub demo:bool,pub identity:bool,pub connected:bool,pub capital:bool,pub clock:bool,pub emergency_ok:bool,pub session:u64
 }
 impl Account {
  pub fn validate(self,bound:u64)->Result<(),Why>{
   for (ok,r) in [(self.demo,"real"),(self.identity,"identity"),(self.connected,"connection"),(self.capital,"capital"),(self.clock,"clock"),(self.emergency_ok,"stop"),(self.session==bound && bound!=0,"restart")]{
    if !ok{return Err(r)}
   }
   Ok(())
  }
 }
}
pub mod resource_monitor{
 use super::*;
 pub fn allow(free_mib:u64,disk_mib:u64)->Result<(),Why>{
  if free_mib<2048 || disk_mib<7168 {Err("resources")}else{Ok(())}
 }
}
pub mod quote_ingestion{
 use super::*;
 #[derive(Clone,Copy)]
 pub struct Quote{pub ms:TimestampMillis,pub bid:PriceTicks,pub ask:PriceTicks}
 pub fn validate(prev:i64,t:i64,q:Quote)->Result<(),Why>{
  if q.ms.0<prev || q.ms.0<t-FRAME || q.ms.0>=t || q.bid.0<=0 || q.bid.0>q.ask.0 || q.ask.0>i32::MAX as i64 {return Err("quote")}
  Ok(())
 }
}
pub mod bar_builder {
 use super::*;
 include!("../vendor/aggregate.rs");
 pub fn bar(t:i64,bytes:&[u8])->Result<[f64;10],Why>{
  if bytes.is_empty() || bytes.len()%12!=0{return Err("missing")}
  let mut tv=Vec::with_capacity(bytes.len()/12);
  let mut bv=Vec::with_capacity(tv.capacity());
  let mut av=Vec::with_capacity(tv.capacity());
  let mut previous=t-FRAME;
  for x in bytes.chunks_exact(12) {
   let get=|off:usize|i32::from_le_bytes(x[off..off+4].try_into().unwrap()) as i64;
   let q=quote_ingestion::Quote{ms:TimestampMillis(t-FRAME+get(0)),bid:PriceTicks(get(4)),ask:PriceTicks(get(8))};
   quote_ingestion::validate(previous,t,q)?;
   tv.push(q.ms.0);bv.push(q.bid.0);av.push(q.ask.0);previous=q.ms.0;
  }
  let bars=aggregate(&Tape{t:&tv,b:&bv,a:&av},FRAME);
  if bars.len()!=1 || bars[0][9]!=1. || bars[0][1]!=t as f64{return Err("gap")}
  Ok(bars[0])
 }
}
pub mod dependency_registry{
 use super::*;
 #[derive(Clone,Copy)]
 pub struct State{pub local:bool,pub valid_previous:bool,pub verified_cross:bool,pub hash_ok:bool}
 impl State{
  pub fn accept(self,individual:bool)->Result<(),Why>{
   if !self.hash_ok || !self.verified_cross{return Err("integrity")}
   if !self.local || (individual && !self.valid_previous) {return Err("context")}
   Ok(())
  }
 }
 pub fn policy(permitted:[bool;4],individual:bool)->[bool;4]{
  if !individual && permitted.contains(&false){[false;4]}else{permitted}
 }
}
pub mod prediction_transport {
 use super::*;
 #[derive(Debug,Clone,Copy)]
 pub struct Signal{pub t:i64,pub j:u8,pub seal:i64,pub capture:i64,pub commit:i64,pub seen:i64,pub side:i8,pub buy:f64,pub sell:f64,pub atr:f64}
 impl Signal {
  pub fn validate(self)->Result<(),Why>{
   if self.j>=4 || !self.buy.is_finite() || !self.sell.is_finite() || !self.atr.is_finite() || self.atr<=0. {return Err("number")}
   if !market_clock::timely(self.t,self.capture,self.seal,self.commit,self.seen){return Err("late")}
   let side=if self.buy.max(self.sell)<0.1{0}else if self.buy>=self.sell{1}else{-1};
   if side!=self.side{return Err("side")}
   Ok(())
  }
 }
}
pub mod instrument_queue{
 use super::*;
 use std::{collections::VecDeque,time::Instant};
 pub struct Msg<T>{pub t:i64,pub seq:i64,pub capture:i64,pub arrival:i64,pub start:Instant,pub value:T}
 pub struct Lane<T>{pub buf:VecDeque<Msg<T>>,pub depth:usize,pub losses:usize,pub invalid:std::collections::BTreeSet<i64>,last:i64}
 impl<T> Lane<T>{
  pub fn new(depth:usize)->Self{Self{buf:VecDeque::with_capacity(depth),depth,losses:0,invalid:Default::default(),last:0}}
  pub fn offer(&mut self,m:Msg<T>)->Result<(),Why>{
   if m.seq<=self.last{return Err("duplicate")}
   self.last=m.seq;
   if self.buf.len()>=self.depth {self.losses+=1;self.invalid.insert(m.t);return Err("queue_full")}
   self.buf.push_back(m);Ok(())
  }
  pub fn take(&mut self)->Option<Result<Msg<T>,Why>>{
   self.buf.pop_front().map(|m|if self.invalid.contains(&m.t){Err("coverage_lost")}else{Ok(m)})
  }
 }
}
pub mod event_journal {
 use std::{path::Path,fs::OpenOptions,io::{Write,Result}};
 // One immutable-by-protocol segment per batch. No overwrites on restart.
 pub fn seal(p:&Path,data:&[u8])->Result<()>{
  let mut f=OpenOptions::new().write(true).create_new(true).open(p)?;
  f.write_all(data)?;f.sync_all()
 }
}
#[cfg(test)] mod tests{
 use super::*;
 use instrument_queue::*;
 use std::time::Instant;
 fn m(t:i64,i:i64)->Msg<()> {Msg{t,seq:i,capture:t+2,arrival:t+3,start:Instant::now(),value:()}}
 #[test]fn isolates(){let mut lanes:[Lane<()>;4]=std::array::from_fn(|_|Lane::new(1));
  lanes[0].offer(m(FRAME,1)).unwrap();assert_eq!(lanes[0].offer(m(FRAME,2)),Err("queue_full"));
  lanes[1].offer(m(FRAME,1)).unwrap();assert!(lanes[1].take().unwrap().is_ok());assert_eq!(lanes[0].take().unwrap().err(),Some("coverage_lost"));
  assert_eq!(lanes[1].offer(m(FRAME,1)),Err("duplicate"));assert_eq!(lanes[0].losses,1)}
 #[test]fn account(){use integrity_validator::Account;let x=Account{demo:true,identity:true,connected:true,capital:true,clock:true,emergency_ok:true,session:1};
  for a in [Account{demo:false,..x},Account{identity:false,..x},Account{capital:false,..x},Account{clock:false,..x},Account{emergency_ok:false,..x},Account{connected:false,..x},Account{session:2,..x}]{assert!(a.validate(1).is_err())}
  assert!(x.validate(1).is_ok());assert!(resource_monitor::allow(2000,9000).is_err());}
 #[test]fn boundaries(){assert!(market_clock::timely(FRAME,FRAME,FRAME,FRAME,FRAME+999));assert!(!market_clock::timely(FRAME,FRAME,FRAME,FRAME,FRAME+1000));
 assert!(!market_clock::timely(FRAME,FRAME+1,FRAME,FRAME,FRAME+1));}
 #[test]fn dependencies(){let a=[false,true,true,true];assert_eq!(dependency_registry::policy(a,false),[false;4]);assert_eq!(dependency_registry::policy(a,true),a);
 assert!(dependency_registry::State{local:true,valid_previous:true,verified_cross:false,hash_ok:true}.accept(true).is_err());}
 #[test]fn bad_quotes(){assert!(bar_builder::bar(FRAME,&[]).is_err());assert!(bar_builder::bar(FRAME,&[0;12]).is_err());}
 #[test]fn restart(){let p=std::env::temp_dir().join(format!("qrt_{}_{}.tmp",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
 event_journal::seal(&p,b"one").unwrap();assert!(event_journal::seal(&p,b"two").is_err());assert_eq!(std::fs::read(&p).unwrap(),b"one");std::fs::remove_file(p).unwrap();}
}
