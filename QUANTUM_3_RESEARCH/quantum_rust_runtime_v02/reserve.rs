//! Offline replay. No broker, account, network or order methods.
use std::collections::HashMap;
use std::{fs,io::{Write,BufWriter},collections::{HashSet},env,path::Path};
type Out=BufWriter<fs::File>;
const DAY:i64=86400000;
const INF:f64=1e30;
const INIT:f64=10000.;
const NAMES:[&str;6]=["Core","HybridV1","V1","HybridP3","Logit","P3"];
#[derive(Clone,Copy)]
struct Contract{unit:f64,step:f64,max:f64,fee:f64,level:f64,lev:f64}
fn spec(j:usize)->Contract {
 assert!(j<4);
 if j==0{Contract{unit:1.,step:0.01,max:10.,fee:9.,level:20.,lev:800.}}
 else{Contract{unit:0.01,step:0.1,max:[0.,100.,150.,100.][j],fee:2.,level:[0.,150.,50.,300.][j],lev:400.}}
}
#[derive(Clone,Copy,Default,Debug)]
struct Tick{t:i64,j:usize,b:i32,a:i32}
fn read_ticks(root:&Path,day:i64)->Vec<Tick>{
 let raw=fs::read(root.join(format!("{}.bin",day))).unwrap();
 assert!(raw.len()%16==0);let mut t0=0;
 raw.chunks_exact(16).map(|z|{
 let col=|i:usize|i32::from_le_bytes(z[i*4..4*i+4].try_into().unwrap());
 let r=Tick{t:day*DAY+col(0) as i64,j:col(1) as usize,b:col(2),a:col(3)};
 assert!(r.j<4 && r.t>=t0 && r.t/DAY==day && r.b>0 && r.a>=r.b);
 t0=r.t;r}).collect()
}
#[derive(Clone,Copy,Default)]
struct Job{id:i64,mask:i64,j:usize,t:i64,side:f64,sl:f64,tp:f64,expiry:i64,orig:i64,ref_fill:i64,ref_px:f64,ref_end:i64,ref_exit:f64}
#[derive(Clone,Copy,Default)]
struct Fill{ta:i64,tf:i64,overnight:i64,fin:f64,barrier_gap:f64,gap_ms:i64,z:Job,why:i64,fi:usize,xi:usize,when:i64,exit_t:i64,entry:f64,exit:f64,fee:f64,mfe:f64,mae:f64,sp:f64,gross:f64,cap:f64,slip:f64}
#[derive(Clone,Copy,Default)]
struct Shock {name:&'static str,wide:bool,delay:i64,slip:f64,fee:f64,gap:bool}
fn shock(name:&'static str)->Shock{
 let combo=name=="mix";
 Shock{name,wide:name=="spread150"||combo,delay:if name=="latency3"||combo{3000}else{1000},slip:if name=="slip1"||combo{1.}else{0.},fee:if name=="fee200"||combo{2.}else{1.},gap:name=="gap3R"}
}
fn quote(t:Tick,s:Shock)->(f64,f64){
 let e=if s.name=="spread2"{t.a-t.b}else if s.wide{(t.a-t.b+1)/2}else{0};
 ((t.b-e/2) as f64,(t.a+e-e/2) as f64)
}
fn unit_net(x:Fill)->f64{(x.z.side*(x.exit-x.entry)-x.fee-x.fin)*spec(x.z.j).unit}
fn price_job(z:Job,tape:&[Tick],idx:&[usize],sh:Shock,live:bool)->Fill{
 let mut f=Fill{z,fee:spec(z.j).fee*sh.fee,..Fill::default()};
 if z.orig==0 && sh.name=="mix"{return f}
 let begin=idx.partition_point(|&i|tape[i].t<z.t+sh.delay);
 if begin>=idx.len(){return f}
 let fi=idx[begin];let first=tape[fi];let side=z.side;
 if first.t>z.t+sh.delay+if sh.name=="five"{4000}else{5000} || first.t>=z.expiry{return f}
 let (b,a)=quote(first,sh);
 let p=(if side>0.{a}else{b})+side*sh.slip;
 f.fi=fi;f.when=first.t;f.entry=p;
 let y=if side>0.{b}else{a};
 if (p-z.sl)*side<=0.||(z.tp-p)*side<=0.||((y-z.sl)*side).min((z.tp-y)*side)<spec(z.j).level{f.why=-1;return f}
 if sh.delay>1000{
  for &u in &idx[idx.partition_point(|&i|tape[i].t<z.t+1000)..begin]{
   let (l,h)=quote(tape[u],sh);let v=if side>0.{l}else{h};
   if (v-z.sl)*side<=0.||(z.tp-v)*side<=0.{f.why=-3;return f}
  }
 }
 let dist=(z.sl-p).abs();
 let mut last=first.t; f.xi=usize::MAX;
 f.why=-2;f.xi=fi;
 for &i in &idx[begin..] {
  let tick=tape[i];
  f.gap_ms=f.gap_ms.max(tick.t-last);
  if sh.name=="missing" && tick.t-first.t>=300000 {f.exit_t=last;return f} if tick.t-last>60000 && !scheduled(last,tick.t,z.j){ f.exit_t=last;return f }
  f.overnight=night_count(first.t,tick.t);
  f.fin=f.overnight as f64*p*carry(sh);
  last=tick.t;f.xi=i;
  let (l,h)=quote(tick,sh);let v=if side>0.{l}else{h};
  let path=side*(v-p);
  if path/dist>f.mfe{f.mfe=path/dist;f.tf=tick.t}if -path/dist>f.mae{f.mae= -path/dist;f.ta=tick.t}
  let why=if side*(v-z.sl)<=0.{1}else if side*(v-z.tp)>=0.{2}else if tick.t>=z.expiry{3}else{continue};
  let jump=if sh.gap&&why==1{2.*dist}else{0.};
  let x=(if why==2{z.tp}else{v})-side*(sh.slip+jump);
  f.barrier_gap=if why==1{(v-z.sl).abs()}else{0.};f.exit=x;f.exit_t=tick.t;f.why=why;
  f.sp=(a-b+h-l)*0.5;f.slip=sh.slip*2.+jump;
  f.gross=side*(l+h-b-a)*0.5;f.cap=if why==2{side*(v-z.tp)}else{0.};
  assert!((f.gross-f.sp-f.cap-f.slip-f.fee-f.fin-unit_net(f)/spec(z.j).unit).abs()<1e-7);
  return f
 }
 if live && last<z.expiry{f.why=-5;f.exit_t=last;}
 f
}
#[derive(Clone,Copy)]
struct Policy{n:&'static str,count:usize,per:usize,indices:f64,total:f64,streak:bool,day:f64,dd:f64}
fn policy(n:&'static str)->Policy{
 let a=Policy{n,count:2,per:1,indices:0.0025,total:0.005,streak:true,day:0.015,dd:0.03};
 let b=Policy{n,count:4,per:2,indices:0.005,total:0.01,streak:false,day:0.02,dd:0.06};
 let c=Policy{n,count:8,per:3,indices:0.01,total:0.02,streak:false,day:0.04,dd:0.10};
 let d=Policy{n,count:usize::MAX,per:usize::MAX,indices:INF,total:INF,streak:false,day:INF,dd:INF};
 match n{
 "A"=>a,"Flexible"=>Policy{per:2,..a},"B"=>b,"C"=>c,"D"|"REF"=>d,
 "no_slots"=>Policy{count:d.count,..a},"no_symbol"=>Policy{per:d.per,..a},
 "no_indices"=>Policy{indices:INF,..a},"no_streak"=>Policy{streak:false,..a},
 "no_day"=>Policy{day:INF,..a},"no_dd"=>Policy{dd:INF,..a},"no_total"=>Policy{total:INF,..a},
 "eqB"=>Policy{total:a.total,indices:a.indices,..b},
 "eqC"=>Policy{total:a.total,indices:a.indices,..c},
 "eqD"=>Policy{total:a.total,indices:a.indices,..d},
 _=>panic!("unknown policy")}
}
fn reduce(x:usize)->f64{match x{0|1=>1.,2=>0.75,3=>0.50,_=>0.25}}
fn lots(cap:f64,free:f64,loss:f64,mm:f64,c:Contract)->f64{
 assert!(loss>0.&&mm>0.);
 let v=if cap>0. && free>0.{size(cap,free,c.unit,c.step,c.max,loss/c.unit,mm*c.lev/c.unit,c.lev)}else{0.};
 (v.max(0.)*1e8).round()/1e8
}
#[derive(Clone,Copy)]
struct Active{f:Fill,q:f64,mm:f64,risk:f64,pnl:f64}
#[derive(Default)]
struct Day{open:f64,low:f64,top:f64,dip:f64,dip_pct:f64,worst:f64,margin:f64,used:f64,us:f64,us_side:f64,slots:usize,neg:usize,neg_amt:f64,margin_floor:f64,day_lock:bool,updates:i64,last:i64,dd_at:i64}
struct Book{recent:Vec<Fill>,repeats:Vec<(i64,i64,bool)>,lost:bool,allocated:f64,model:usize,p:Policy,sh:Shock,cash:f64,peak:f64,peak_time:i64,max_under:i64,under:i64,dd_lock:bool,ruin:bool,streak:usize,active:Vec<Active>,cnt:[usize;4],day:Day}
fn event_ms(f:&Fill,s:Shock)->i64{
 if f.when>0{f.when}else{(f.z.t+s.delay+if s.name=="five"{4000}else{5000}).min(f.z.expiry)}
}
impl Book{
 fn new(m:usize,p:Policy,sh:Shock)->Self{Self{recent:vec![],repeats:vec![],lost:false,allocated:0.,model:m,p,sh,cash:INIT,peak:INIT,peak_time:0,max_under:0,under:0,dd_lock:false,ruin:false,streak:0,active:vec![],cnt:[0;4],day:Day::default()}}
 fn start(&mut self,day:i64){
  let op=self.cash+self.active.iter().map(|a|a.pnl).sum::<f64>();self.day=Day{open:op,low:op,top:op,margin_floor:op,last:day*DAY,..Day::default()};
 }
 fn mark(&mut self,t:i64){
  let mut eq=self.cash;let mut mm=0.;let mut used=0.;let mut us=0.;let mut side=0.;let mut losses=0.;let mut n=0;
  for a in &self.active{
   eq+=a.pnl;mm+=a.mm;used+=a.risk;
   if a.f.z.j>0{us+=a.risk;side+=a.risk*a.f.z.side}
   if a.pnl<0.{losses-=a.pnl;n+=1}
  }
  let d=&mut self.day;
  d.updates+=1;d.margin_floor=d.margin_floor.min(eq-mm);d.slots=d.slots.max(self.active.len());d.margin=d.margin.max(mm);
  d.used=d.used.max(used);d.us=d.us.max(us);d.us_side=d.us_side.max(side.abs());d.neg=d.neg.max(n);d.neg_amt=d.neg_amt.max(losses);
  d.low=d.low.min(eq);d.top=d.top.max(eq);
  if eq>=self.peak{
   if self.under>0{self.max_under=self.max_under.max(t-self.under);self.under=0;}
   self.peak=eq;self.peak_time=t
  }else if self.under==0{self.under=t;}
  if self.peak-eq>d.dip{d.dd_at=t;d.dip=self.peak-eq}
  d.dip_pct=d.dip_pct.max(1.-eq/self.peak);
  d.worst=d.worst.max(1.-eq/d.open.max(1e-9));
  if eq<=d.open*(1.-self.p.day){d.day_lock=true}
  if eq<=self.peak*(1.-self.p.dd){self.dd_lock=true}
  if eq<=0.{self.ruin=true}
  d.last=t;
 }
 fn tick(&mut self,ix:usize,tick:Tick){
  let ix=global_ix(tick.t,ix);
  if self.cnt[tick.j]==0{return}
  let (b,h)=quote(tick,self.sh);
  let mut k=0;
  while k<self.active.len(){
   let a=&mut self.active[k];let f=a.f;
   if f.z.j!=tick.j{k+=1;continue}
   if f.why<0 && ix>f.xi{ self.lost=true;k+=1;continue }
   let s=f.z.side;
   a.pnl=a.q*spec(tick.j).unit*((if s>0.{b}else{h})-f.entry).mul_add(s,-f.fee-night_count(f.when,tick.t) as f64*f.entry*carry(self.sh));
   if ix==f.xi && f.why>0{
    let net=a.q*unit_net(f);self.cash+=net; if f.z.mask&4!=0 && net<0.{self.recent.push(f);}
    self.streak=if net<0.{self.streak+1}else{0};
    self.cnt[tick.j]-=1;self.active.remove(k);
   }else{k+=1;}
  }
  self.mark(tick.t)
 }
 fn advance(&mut self,cur:&mut usize,until:usize,tape:&[Tick]){
  if until<=*cur{return}
  if !self.active.is_empty(){
   for i in *cur..until{
    if self.active.is_empty(){break}
    self.tick(i,tape[i]);
   }
  }
  *cur=until;
 }
 fn run(&mut self,day:i64,fs:&[Fill],tape:&[Tick],scenario:&str,meta:&HashMap<i64,Meta>,audit:&mut Out,daily:&mut Out,extra:&mut Out){
  self.start(day);
  let mut cur=0;let p=self.p;let m=self.model;let legacy=self.sh.name=="legacy";
  let mut rows=fs.iter().filter(|f|(1<<m)&f.z.mask!=0).collect::<Vec<_>>();
  // The event clock is driven only by the first eligible quote or by the timeout.
  // Stable input order is the frozen priority for equal timestamps.
  if !legacy{rows.sort_by_key(|f|event_ms(f,self.sh))}
  for f in rows{
   let z=f.z;let c=spec(z.j);
   
   let priced=matches!(f.why,1|2|3|-2|-5);
   let pending=priced&&cur>0 && f.when<tape[cur-1].t;
   assert!(!pending || legacy);
   let mut why=match f.why{0=>"no_quote",-1=>"contract",-3=>"expired_path",_ if pending=>"pending_clock",_=>"accepted"};
   if !pending&&priced{self.advance(&mut cur,f.fi+1,tape)}
   else if !priced {let ix=if legacy{tape.partition_point(|tick|tick.t<=z.t)}else{tape.partition_point(|tick|tick.t<event_ms(f,self.sh))}; self.advance(&mut cur,ix,tape)}
   let mut veto=false;
   if scenario=="repeat" && z.mask&4!=0{
    if let Some(r)=self.recent.iter().rev().find(|r|r.z.j==z.j && r.exit_t<z.t){
     if r.z.side==z.side && r.exit_t<z.t && z.t-r.exit_t<=3600000 && meta.contains_key(&z.id){
       let a=meta[&r.z.id];let b=meta[&z.id];
       let fresh=(z.t-300000>=r.exit_t) && (b.br==z.side || (a.mom*z.side<=0. && b.mom*z.side>0.));
       self.repeats.push((z.id,r.z.id,fresh));veto=scenario=="repeat" && !fresh;
     }
    }
   }
   let mut eq=self.cash;let mut margin=0.;let mut used=0.;let mut us=0.;
   for a in &self.active{
    eq+=a.pnl;margin+=a.mm;let reserve=a.risk+a.pnl.max(0.);
    used+=reserve;if a.f.z.j>0{us+=reserve}
   }
   let base=eq.min(self.cash).max(0.);let asked=base*0.0025;
   let rate=if p.streak{reduce(self.streak)}else{1.};
   
   let mut local=*f;
   let (policy,stress)=scenario.split('-').next().unwrap().split_once('_').unwrap();
   let sp=if priced{(tape[f.fi].a-tape[f.fi].b) as f64}else{0.};
   let reserve=match policy{"S0"=>0.,"S1"=>1.,"S2"=>2.,"S3"=>5.,"S4"=>sp,_=>unreachable!()};
   let slip=match stress{"tick"=>1.,"sp25" if z.j==2=>25.,"sp50" if z.j==2=>50.,"spread"=>sp,_=>0.};
   let loss=((f.entry-z.sl).abs()+f.fee+reserve)*c.unit;
   let realised=((f.entry-z.sl).abs()+f.fee+slip)*c.unit;

   let mm=f.entry*c.unit/c.lev;
   let free=eq-margin;
   let qty0=if priced{lots(asked,free,loss,mm,c)}else{0.};
   let mut budget=asked;
   let mut bind="individual";
   let mut q=0.;
   if priced && !pending{
    let lim=[(if self.sh.name=="cap"{5000.-self.allocated}else{INF},"total_spent"),
     (asked*rate,"streak"),(base*p.total-used,"aggregate"),
     (if z.j!=0{base*p.indices-us}else if us>base*p.indices+1e-9{0.}else{INF},"indices"),
     (base-self.day.open*(1.-p.day)-used,"daily"),
     (base-self.peak*(1.-p.dd)-used,"drawdown"),
     (free/mm*loss,"margin")];
    for (cap,name) in lim{if cap<budget-1e-9{budget=cap;bind=name}}
    if self.lost{why="censored_path"}else if veto{why="same_thesis"}else if self.ruin||base<=0.{why="insolvency"}
    else if self.dd_lock{why="dd_latched"}
    else if self.day.day_lock{why="day_latched"}
    else if self.cnt[z.j]>=p.per{why="instrument"}
    else if self.active.len()>=p.count{why="slots"}
    else if free<c.step*mm-1e-9{why="margin"}
    else{
     q=lots(budget,free,loss,mm,c);
     if q<c.step{why=bind}
    }
    
   }
   let open=self.active.iter().map(|r|r.f.z.id.to_string()).collect::<Vec<_>>().join(";");
   
   let promised=loss*q;
   let risk=if stress=="parity"{promised}else{realised*q};
   if q>0.{
    local.entry+=slip*z.side;local.slip+=slip;
    local.fin=local.overnight as f64*local.entry*carry(self.sh);
    if risk>budget+1e-10{
     // Counterfactual immediate liquidation at the executable opposing quote, then hold.
     let (bid,ask)=quote(tape[f.fi],self.sh);
     local.why=4;local.exit_t=f.when;local.exit=if z.side>0.{bid}else{ask};
     local.sp=sp;local.cap=0.;local.fin=0.;local.xi=global_ix(f.when,f.fi);
     self.lost=true;
    }
   }
   writeln!(extra,"{},{},{},{},{},{},{},{},{},{},{},{},{},{},{}",NAMES[m],p.n,scenario,z.id,z.j,sp,reserve,slip,q,budget,promised,risk,local.why,if priced&&budget<loss*c.step&&budget>0.{1}else{0},bind).unwrap();
   let f=&local;

   self.allocated+=risk;
   if self.sh.name=="cap"{assert!(self.allocated<=5000.000001)}
   let cost=(f.sp+f.slip+f.fee+f.fin)*c.unit;
   let unit=if f.why>0{unit_net(*f)}else{f64::NAN};
   let actual=if q>0.{unit*q}else{f64::NAN};
   let alt=if qty0>0.{unit*qty0}else{f64::NAN};
   let room=if matches!(why,"instrument"|"slots"|"day_latched"|"dd_latched"|"pending_clock"|"insolvency")||!priced{0.}else{budget.max(0.)};
   let row=format!("{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{}",NAMES[m],p.n,scenario,day,z.id,why,bind,self.cash,eq,self.streak,asked,room,open,used,us,q,risk,q*mm,actual,qty0);
   writeln!(audit,"{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{}",row,alt,cost*qty0,cost*q,f.mfe,f.mae,f.when,f.entry,f.exit_t,f.exit,f.why,f.sp,f.slip,f.cap,f.fee,loss,free).unwrap();
   if q>0.{
    assert!(priced&&why=="accepted" && !pending);
    {
     assert!(promised<=budget+1e-6 && promised<=asked+1e-6 && q*mm<=free+1e-6);
     assert!(promised+used<=p.total*base+1e-6 && us+if z.j==0{0.}else{promised}<=p.indices*base+1e-6);
    }
    let (b,a)=quote(tape[f.fi],self.sh);
    let v=if z.side>0.{b}else{a};
    let pnl=((v-f.entry)*z.side-f.fee)*q*c.unit;
    self.active.push(Active{f:*f,q,risk,mm:q*mm,pnl});self.cnt[z.j]+=1;
    self.mark(f.when);
    if f.xi==global_ix(f.when,f.fi) && f.why>0{self.tick(f.fi,tape[f.fi])}
    // If other symbols at the same millisecond already advanced the cursor,
    // account for subsequent same-ms marks on this instrument only.
    if !legacy && f.fi+1<cur{
     for i in f.fi+1..cur{assert_eq!(tape[i].t,f.when);if tape[i].j==z.j{self.tick(i,tape[i])}}
    }
   }
  }
  self.advance(&mut cur,tape.len(),tape);
  let d=&self.day;
  let unresolved=self.active.len();
  
  let mut held=0.;
  for a in &self.active{held+=a.risk;}
  writeln!(daily,"{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{}",NAMES[m],p.n,scenario,day,d.open,self.cash,d.low,d.top,d.dip,d.dip_pct,d.worst,d.margin,d.margin_floor,d.used,d.us,d.us_side,d.slots,d.neg,d.neg_amt,d.updates,d.dd_at,self.max_under,self.under,self.dd_lock,d.day_lock,self.ruin,unresolved,held,self.peak).unwrap();
  // Carry open positions and their marks into the next day.
 }
}
fn open(p:&Path)->Out{BufWriter::new(fs::File::create(p).unwrap())}
fn lines(p:&Path)->Vec<String>{fs::read_to_string(p).unwrap().lines().map(str::to_string).collect()}

#[derive(Clone,Copy,Default)]
struct Meta{atr:f64,mom:f64,br:f64,trend:f64}
fn global_ix(t:i64,k:usize)->usize{assert!(k<10_000_000);(t/DAY) as usize*10_000_000+k}
fn night_count(t:i64,u:i64)->i64{(u+10800000)/DAY-(t+10800000)/DAY}
fn scheduled(a:i64,b:i64,j:usize)->bool{
 let d=a/DAY;let w=(d+3)%7;
 // US Eastern standard time is used for the winter break. Accept only the observed close/open pair.
 let winter=(a%DAY)/60000>=1300;
 let shift=if winter{60}else{0};
 let (close,op,days)=if w==4{(1245,if j==0{1330}else{1325},2)}
 else if w<4{(1259,if j==0{1325}else{1321},0)}else{return false};
 (a-(d*DAY+(close+shift)*60000)).abs()<=60000 && (b-((d+days)*DAY+(op+shift)*60000)).abs()<=60000 && b>a
}
fn mark_exit(mut f:Fill,days:&[(usize,i64)])->Fill{
 if f.why!=0 && f.why != -1 {
 let mut offset=0;let mut day=days[0].1;
 for &(k,d) in days{if k<=f.xi {offset=k;day=d}}
 f.xi=global_ix(day*DAY,f.xi-offset);
 }
 f
}
fn load_jobs(p:&Path)->Vec<Job>{
 let mut jobs=vec![];let mut ids=HashSet::new();let mut prev=0;
 for line in lines(p){
  let a=line.split(',').map(|x|x.parse::<i64>().unwrap()).collect::<Vec<_>>();assert_eq!(a.len(),13);
  let z=Job{id:a[0],mask:a[1],j:a[2] as usize,t:a[3],side:a[4] as f64,sl:a[5] as f64,tp:a[6] as f64,expiry:a[7],orig:a[8],ref_fill:a[9],ref_px:a[10] as f64,ref_end:a[11],ref_exit:a[12] as f64};
  assert!(ids.insert(z.id)&&z.j<4&&z.side.abs()==1.&&z.t>=prev&&z.expiry>z.t);
  prev=z.t;jobs.push(z)
 }jobs
}

pub fn size(cap:f64,free:f64,unit:f64,step:f64,maximum:f64,loss:f64,price:f64,lev:f64)->f64{
 if !loss.is_finite()||loss<=0.||price<=0.||cap<=0.||free<=0.{return 0.}
 let raw=(cap/(loss*unit)).min(free*lev/(price*unit)).min(maximum);
 let q=(raw/step+1e-10).floor()*step;
 assert!(q*unit*loss<=cap+1e-6 && q*unit*price<=free*lev+1e-6);
 (q*1e8).round()/1e8
}

fn carry(sh:Shock)->f64{if sh.name=="exact"{0.}else{0.001}}
fn main(){
 let root=Path::new("work");let src=root.join("tape");
 let jobs=load_jobs(&root.join("jobs.txt"));let neural_ids=lines(&root.join("neural.txt")).into_iter().map(|x|x.parse::<i64>().unwrap()).collect::<HashSet<_>>();
 let mut audit=open(&root.join("audit.csv"));let mut daily=open(&root.join("days.csv"));let mut extra=open(&root.join("extra.csv"));
 writeln!(extra,"model,policy,test,uid,j,spread,reserve,slip,lots,budget,reserved,effective,reason,minimum_short,binding").unwrap();
{
 writeln!(audit,"model,policy,test,day_i,uid,reason,binding,cash,equity,streak,requested,available,open_ids,reserved,reserved_us,lots,risk,margin,net,alt_lots,alternative,alt_cost,cost,mfe_r,mae_r,fill_ms,fill_ticks,closed_ms,close_ticks,outcome,spread_ticks,slip_ticks,cap_ticks,fee_ticks,loss_per_lot,free_before").unwrap();
 writeln!(daily,"model,policy,test,day_i,opening,cash,low,high,dd_usd,dd_pct,worst_day,margin,min_free,nominal,us,directional_us,positions,negative_count,negative_usd,marks,dd_at,recovery_ms,under_since,dd_locked,day_locked,insolvent,unresolved,unpriced_reserve,peak").unwrap();
}
 let mut books=vec![];
 for ttl in [0,60]{
 for model in [1,3]{
 let pol=policy(if model==1{"Flexible"}else{"B"});
 for p in ["S0","S1","S2","S3","S4"]{
 for stress in ["base","tick","sp25","sp50","spread","parity"]{
 if stress=="parity"&&(ttl!=0||p!="S1"){continue}
 let sh=if ttl==60{shock("exact")}else{shock("base")};
 books.push((ttl,format!("{p}_{stress}"),Book::new(model,pol,sh)));
 }}}}
 let empty=HashMap::new();
 for day in 20574..=20696 {
 assert!(!Path::new("STOP").exists());
 let selected=jobs.iter().filter(|x|x.t/DAY==day).copied().collect::<Vec<_>>();
 if selected.is_empty()&&books.iter().all(|x|x.2.active.is_empty()){continue}
 let mut tape=read_ticks(&src,day);let n=tape.len();let mut split=vec![(0,day)];let mut idx:[Vec<usize>;4]=Default::default();
 for(i,q)in tape.iter().enumerate(){idx[q.j].push(i)}
 // Read future prices only for outcomes, never to construct a level or select a side.
 // One day plus up to a week for the carried path. A truncated path stays censored.
 if !selected.is_empty()&&selected.iter().any(|z|neural_ids.contains(&z.id)){
 for d in day+1..=(day+7).min(20696){
 let tail=read_ticks(&src,d);if tail.is_empty(){continue}
 split.push((tape.len(),d));for(i,q)in tail.iter().enumerate(){idx[q.j].push(tape.len()+i)}
 tape.extend(tail);
 if d>day+2 && selected.iter().all(|z|!neural_ids.contains(&z.id)||idx[z.j].last().is_some_and(|&i|tape[i].t-z.t>2*DAY)){break}
 }}

 let mut by=[vec![],vec![]];
 for z in selected{
  for k in 0..2{
   let expiry=if k==0&&neural_ids.contains(&z.id){i64::MAX}else{z.expiry};
   let sh=shock(if k==1{"exact"}else{"base"});
   let f=mark_exit(price_job(Job{expiry,..z},&tape,&idx[z.j],sh,true),&split);
   if k==1{assert!(f.why==z.orig && (z.orig==0 || (z.ref_fill==f.when && z.ref_px==f.entry && z.ref_end==f.exit_t && z.ref_exit==f.exit)));}
   by[k].push(f);
  }
 }
 for (ttl,label,b) in &mut books{
   let tag=format!("{}-{}",label,ttl);
   b.run(day,&by[if *ttl==0{0}else{1}],&tape[..n],&tag,&empty,&mut audit,&mut daily,&mut extra);
 }
 }
}
