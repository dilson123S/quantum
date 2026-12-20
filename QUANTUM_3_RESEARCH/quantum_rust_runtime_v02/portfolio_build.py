import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
# Generate a standalone offline Rust replay from exact archived motor.
hashes=load(G/'SHA256.json')
def src(rel):
 k='rust/src/'+rel;assert sha(G/k)==hashes[k];return (G/k).read_text(encoding='utf8')
s=src('bin/portfolio.rs').split('include!("../engine.inc")')[0]
s=s.replace('nanojev_geometry::position_sizing::size','size')
def sub(k,v):
 global s
 assert s.count(k)==1,k
 s=s.replace(k,v)
sub('let loss=((f.entry-z.sl).abs()+f.fee+reserve(self.sh))*c.unit;',"""
   let mut local=*f;
   let (policy,stress)=scenario.split_once('_').unwrap();
   let sp=if priced{(tape[f.fi].a-tape[f.fi].b) as f64}else{0.};
   let reserve=match policy{"S0"=>0.,"S1"=>1.,"S2"=>2.,"S3"=>5.,"S4"=>sp,_=>unreachable!()};
   let slip=match stress{"tick"=>1.,"sp25" if z.j==2=>25.,"sp50" if z.j==2=>50.,"spread"=>sp,_=>0.};
   let loss=((f.entry-z.sl).abs()+f.fee+reserve)*c.unit;
   let realised=((f.entry-z.sl).abs()+f.fee+slip)*c.unit;
""")
sub('let risk=loss*q;',"""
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
""")
sub('audit:&mut Out,daily:&mut Out','audit:&mut Out,daily:&mut Out,extra:&mut Out')
sub('assert!(risk<=budget+1e-6 && risk<=asked+1e-6 && q*mm<=free+1e-6);','assert!(promised<=budget+1e-6 && promised<=asked+1e-6 && q*mm<=free+1e-6);')
sub('assert!(risk+used<=p.total*base+1e-6 && us+if z.j==0{0.}else{risk}', 'assert!(promised+used<=p.total*base+1e-6 && us+if z.j==0{0.}else{promised}')
s+=src('position_sizing.rs')
inc=src('engine.inc')
s+="""
fn carry(sh:Shock)->f64{if sh.name=="exact"{0.}else{0.001}}
fn main(){
 let root=Path::new("work");let src=root.join("tape");
 let jobs=load_jobs(&root.join("jobs.txt"));let neural_ids=lines(&root.join("neural.txt")).into_iter().map(|x|x.parse::<i64>().unwrap()).collect::<HashSet<_>>();
 let mut audit=open(&root.join("audit.csv"));let mut daily=open(&root.join("days.csv"));let mut extra=open(&root.join("extra.csv"));
 writeln!(extra,"model,policy,test,uid,j,spread,reserve,slip,lots,budget,reserved,effective,reason,minimum_short,binding").unwrap();
"""+src('headers.inc')+"""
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
"""+inc[inc.index(' for day in 20574'):inc.index(' let mut by=')].replace('nanojev_geometry::check();','assert!(!Path::new("STOP").exists());').replace('x.3.active','x.2.active').replace('params.contains_key','neural_ids.contains')+"""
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
"""
s=s.replace('let (policy,stress)=scenario.split_once','let (policy,stress)=scenario.split(\'-\').next().unwrap().split_once')
Path('reserve.rs').write_text(s,encoding='utf8')
