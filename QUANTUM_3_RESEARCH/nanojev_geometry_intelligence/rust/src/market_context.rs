use crate::{*,financial_types::*,structure::*,volatility::*,pivots::*,structural_levels::*};
use std::io::Write;
pub fn history(){
 let mut piv=out("piv");let mut levels=out("levels");let mut ctx=out("context");let mut noise=out("noise");let mut fills=out("paths0");let mut post=out("post");let mut inv=out("inv");
 writeln!(piv,"pivot_id,j,timeframe,pivot_type,pivot_price,pivot_timestamp,confirmation_timestamp,left_bars,right_bars,prominence_atr").unwrap();
 writeln!(levels,"id,level_id,price,timeframe,source,available_timestamp,age,touch_count,last_touch_timestamp,distance_atr,broken_status,recovered,retouched,high,cluster").unwrap();
 writeln!(ctx,"id,timeframe,radius,bar_t,atr,range,close,hh,hl,lh,ll,trend,pierce,break_up,break_down,loss,recovered,retest,compression,expansion,range_state").unwrap();
 writeln!(noise,"id,j,request,atr,spread,median,p90,relvol,jump_rate,adverse_buy,adverse_sell,decision_mid,buffer").unwrap();
 writeln!(fills,"id,side,fill_ms,entry,bid,ask,sl,tp,reason,end_ms,exit,mfe,mae,time_mfe,time_mae,mae15,net_r").unwrap();
 writeln!(post,"id,side,sl_ms,window,target_ms,breakeven_ms,adverse_pre_target,complete").unwrap();
 writeln!(inv,"id,side,entry,level5,level15,rolling20,thesis,opposite").unwrap();
 let mut requests=std::fs::read_to_string("scratch/eval.csv").unwrap();
 requests.push_str("17976114000002,1797611400000,4,1044.531089024324,-1,0,2\n");
 for j in 0..5 {
 let mut bars_by=vec![];
 for k in [1,5,15,60]{
 let b=bars(j,k);
 for (x,y) in b.iter().zip(wilder(&b)){assert!(y==x.atr||(y.is_nan()&&x.atr.is_nan()))}
 let mut pp=vec![];
 for r in [2,5]{
 let all=detect(&b,r);
 for a in all.iter().filter(|x|x.confirmed<if j==4{1797611400001}else{20697*DAY}){
 writeln!(piv,"{j}-{k}-{r}-{}-{},{} ,{k},{},{},{},{},{r},{r},{}",a.t,a.high,j,if a.high{"high"}else{"low"},a.price,a.t,a.confirmed,a.prom).unwrap();
 }
 pp.push((r,all))
 }bars_by.push((k,b,pp))
 }
 let mut day=0;let mut q=vec![];
 for line in requests.lines(){
 let x:Vec<_>=line.split(',').collect();if x[2].parse::<usize>().unwrap()!=j{continue}
 let t=x[1].parse::<i64>().unwrap();let id=x[0];let a=x[3].parse::<f64>().unwrap();
 if t/DAY!=day{check();day=t/DAY;q=ticks(j,day)}
 let lo=q.partition_point(|r|r.t<t-5*MIN);let hi=q.partition_point(|r|r.t<t);
 let pre=&q[lo..hi];assert!(!pre.is_empty());
 let prev=pre.last().unwrap();let mid=(prev.a+prev.b)*0.5;
 let spreads=pre.iter().map(|v|v.a-v.b).collect::<Vec<_>>();let p90=quant(spreads.clone(),0.90);
 let med=quant(spreads,0.5);let buffer=geometry::buffer(a,p90);
 let jumps=pre.windows(2).filter(|z|(z[1].a+z[1].b-z[0].a-z[0].b).abs()>0.2*a).count() as f64/pre.len() as f64;
 let adv=|s:f64|pre.iter().map(|v|s*(pre[0].entry(s)-v.exit(s))).fold(0.,f64::max);
 let mut ll=vec![];let mut vol=0.;let mut trend5=0;
 for (k,b,pp) in &bars_by{
 let b=&b[..b.partition_point(|r|r.t<=t)];if b.is_empty(){continue}
 let z=b.last().unwrap();if *k==5{assert_eq!(a,z.atr)}
 let medatr=quant(b[b.len().saturating_sub(61)..b.len()-1].iter().map(|r|r.atr).filter(|v|v.is_finite()).collect(),0.5);
 let rel=z.atr/medatr;if *k==5{vol=rel}
 for (r,ps) in pp{
 let p=confirmed(ps,t);collect(b,p,*k,*r,&mut ll);
 let h=pair(p,true);let l=pair(p,false);let tr=trend(h,l);
 if *k==5&&*r==2{trend5=tr}
 let last=|high|p.iter().rev().find(|x|x.high==high).map_or(State::default(),|x|events(b,x.price,if high{1.}else{-1.},x.confirmed));
 let up=last(true);let dn=last(false);
 let lost=(tr>0&&dn.broken)||(tr<0&&up.broken);
 writeln!(ctx,"{id},{k},{r},{},{},{},{},{},{},{},{},{tr},{},{},{},{},{},{},{},{},{}",z.t,z.atr,z.h-z.l,z.c,h[0]>h[1],l[0]>l[1],h[0]<h[1],l[0]<l[1],up.pierce||dn.pierce,up.broken,dn.broken,lost,up.recovered||dn.recovered,up.retest||dn.retest,rel<0.8,rel>1.2,tr==0&&z.c>l[0]&&z.c<h[0]).unwrap()
 }
 }
 writeln!(noise,"{id},{j},{t},{a},{},{med},{p90},{vol},{jumps},{},{},{mid},{buffer}",prev.a-prev.b,adv(1.),adv(-1.)).unwrap();
 let groups=group(&mut ll,a);
 for (i,u) in ll.iter().enumerate(){
 let st=u.state;
 writeln!(levels,"{id},{i},{},{},{},{},{},{},{},{},{},{},{},{},{}",u.price,u.k,u.source,u.at,t-u.at,st.touches,st.last_touch,(u.price-mid)/a,st.broken,st.recovered,st.retest,u.high,groups[i]).unwrap()
 }
 let ix=q.partition_point(|v|v.t<t+1000);
 for s in [1.,-1.]{
 let f=if j==4{Q{t:t+1001,b:730147.,a:730178.}}else if ix<q.len()&&q[ix].t<=t+6000{q[ix]}else{continue};
 let px=f.entry(s);let (sl,tp)=geometry::g0(px,s,a);
 let lvl=|i:usize|invalidation::last(confirmed(&bars_by[i].2[0].1,t),px,s).unwrap_or(f64::NAN);
 let l5=lvl(1);let l15=lvl(2);
 let rr=ll.iter().find(|v|v.source=="rolling20"&&v.k==5&&v.high==(s<0.)).map_or(f64::NAN,|x|x.price);
 let opp=ll.iter().filter(|v|!v.state.broken&&v.high==(s>0.)&&(v.price-px)*s>0.).min_by(|x,y|((x.price-px)*s).total_cmp(&((y.price-px)*s))).map_or(f64::NAN,|x|x.price);
 writeln!(inv,"{id},{s},{px},{l5},{l15},{rr},{},{opp}",if trend5 as f64==s{l5}else{f64::NAN}).unwrap();
 if j==4{continue}
 let o=barrier_engine::resolve(&q,ix,px,s,sl,tp,t+60*MIN);let fee=if j==0{9.}else{2.};
 let r=if o.reason>0{trajectory::priced(s,px,o.exit,fee)/(sl-px).abs()}else{f64::NAN};
 let mae=noise_model::adverse(&q,ix,t,s,a);
 writeln!(fills,"{id},{s},{},{px},{},{},{sl},{tp},{},{},{},{},{},{},{},{mae},{r}",f.t,f.b,f.a,o.reason,o.t,o.exit,o.mfe,o.mae,(o.tf-f.t).max(0),(o.ta-f.t).max(0)).unwrap();
 if o.reason==1 && x[4].parse::<f64>().unwrap()==s{
 for win in [15,30,60,120]{let (hit,be,ad,ok)=counterfactual::post(&q,o.last,o.t+win*MIN,s,px,tp);writeln!(post,"{id},{s},{},{win},{hit},{be},{ad},{ok}",o.t).unwrap()}
 }
 }
 }
 println!("context {j} complete");
 }
}
