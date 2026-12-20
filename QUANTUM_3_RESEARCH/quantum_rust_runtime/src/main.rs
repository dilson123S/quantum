//! Passive benchmark on already decoded, authenticated historical windows. No account API.
use quantum_rust_runtime::{bar_builder,dependency_registry,instrument_queue::{Lane,Msg},prediction_transport::Signal,event_journal};
use std::{env,fs,path::Path,time::Instant};
#[derive(Clone)]
struct Packet<'a>{sig:Signal, data:&'a [u8], trusted:bool,previous:bool}
fn input(raw:&[u8])->Vec<Packet<'_>>{
 let mut out=Vec::new();let mut p=0;
 while p<raw.len(){
 let b=&raw[p..];let i=|pos:usize|i32::from_le_bytes(b[pos..pos+4].try_into().unwrap());
 let f=|pos:usize|f64::from_le_bytes(b[pos..pos+8].try_into().unwrap());
 let t=i64::from_le_bytes(b[..8].try_into().unwrap());
 let n=i(12) as usize;assert!(n<=1000000 && (0..4).contains(&i(8)));
 let sig=Signal{t,j:i(8) as u8,capture:t+i(16) as i64,seal:t+i(20) as i64,commit:t+i(24) as i64,seen:t+i(24) as i64,side:i(28) as i8,buy:f(32),sell:f(40),atr:f(48)};
 out.push(Packet{sig,data:&b[64..64+n*12],trusted:i(56)==1,previous:i(60)==1});p+=64+n*12;
 }
 assert_eq!(out.len()%4,0);out
}
fn main(){
 let args:Vec<_>=env::args().collect();
 assert_eq!(args.len(),4);
 let raw=fs::read(&args[1]).unwrap();let events=input(&raw);
 let mut log=String::from("round,t,j,n,arrival_us,wait_us,work_us,elapsed_us,depth,age_ms,loss,ok_a,ok_b,bar\n");
 let rounds=args[3].parse::<usize>().unwrap();assert!((1..=24).contains(&rounds));
 for k in 0..=rounds{
 let mut lanes:[Lane<&Packet>;4]=std::array::from_fn(|_|Lane::new(4));
 for window in events.chunks_exact(4){
  let base=Instant::now();
  for (j,r) in window.iter().enumerate(){
   assert_eq!(r.sig.j as usize,j);
   lanes[j].offer(Msg{t:r.sig.t,seq:r.sig.t,capture:r.sig.capture,arrival:r.sig.commit,start:Instant::now(),value:r}).unwrap();
  }
  let mut res=[false;4];
  let mut detail=Vec::new();
  for (j,lane) in lanes.iter_mut().enumerate(){
   let depth=lane.buf.len();let x=lane.take().unwrap().unwrap();let start=Instant::now();
   let r=x.value;let s=r.sig;
   let bar=bar_builder::bar(s.t,r.data);
   let dep=dependency_registry::State{local:bar.is_ok(),valid_previous:r.previous,verified_cross:r.trusted,hash_ok:r.trusted};
   res[j]=s.validate().is_ok() && dep.accept(false).is_ok();
   let b=dep.accept(true).is_ok() && res[j];
   let check=bar.map(|v|v.iter().enumerate().skip(2).map(|(ix,f)|*f*(ix+1) as f64).sum::<f64>()).unwrap_or(-1.);
   let age=if r.data.is_empty(){-1}else{s.commit-s.t+300000-i32::from_le_bytes(r.data[r.data.len()-12..r.data.len()-8].try_into().unwrap()) as i64};
   let end=Instant::now();
   detail.push((x.start-base,start-x.start,end-start,depth,age,lane.losses,b,check));
  }
  let accepted=dependency_registry::policy(res,false);
  let elapsed=base.elapsed().as_secs_f64()*1e6;
  if k>0{for (j,(arr,wait,work,depth,age,lost,b,check)) in detail.into_iter().enumerate(){
   let r=&window[j];
   log.push_str(&format!("{},{},{},{},{},{},{},{},{},{},{},{},{},{}\n",k,r.sig.t,j,r.data.len()/12,arr.as_secs_f64()*1e6,wait.as_secs_f64()*1e6,work.as_secs_f64()*1e6,elapsed,depth,age,lost,accepted[j] as u8,b as u8,check));
  }}
 }
 }
 event_journal::seal(Path::new(&args[2]),log.as_bytes()).unwrap();
}
