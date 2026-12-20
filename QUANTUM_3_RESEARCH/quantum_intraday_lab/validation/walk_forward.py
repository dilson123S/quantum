"""Cortes fijos sin ajuste ni traspaso de exposición. No es evaluación prospectiva."""
from common import *
import pandas as pd,numpy as np
from validation.bootstrap import week
from validation.statistical_tests import tests
from validation.robustness import stress,classify
from data.session_calendar import trading,period,schedule
def draw(z):
 top=cash=peak=dd=live=streak=streakmax=0
 for v in z.itertuples():
  live=max(live,peak-(cash+v.min_mark_r),v.within_dd_r)
  peak=max(peak,cash+v.max_mark_r)
  cash+=v.net_r;top=max(cash,top);dd=max(dd,top-cash)
  streak=streak+1 if v.net_r<0 else 0;streakmax=max(streakmax,streak)
 return dd,live,streakmax
def summarize(t,op,rej,days,mode):
 z=t[t.complete].sort_values('entry_time')
 n=len(z);bad=len(t)-n
 w=z[z.net_r>0].net_r;l=z[z.net_r<0].net_r
 dd,live,streak=draw(z)
 wk=z.groupby(z.day.map(week)).net_r.sum()
 missed=op.reason.isin(['coverage','end_of_data','unmatched']).sum()+rej.reason.eq('no_quote').sum()+bad
 valid=max(0,len(op)-missed) if mode!='fixed' else n
 net=z.net_r.sum()
 durs=z.duration_min.sum()
 return dict(setups=len(op) if mode!='fixed' else None,valid_opportunities=valid,n=n,unknown=bad,other_missing=missed-bad,coverage=n/len(t) if len(t) else 0,
    wins=len(w),losses=len(l),flat=n-len(w)-len(l),wr=len(w)/n if n else None,avg_win=w.mean(),avg_loss=l.mean(),
    gross_r=z.gross_r.sum(),spread_r=z.spread_r.sum(),fee_r=z.fee_r.sum(),slippage_r=z.slippage_r.sum(),limit_r=z.limit_r.sum(),costs_r=z.gross_r.sum()-net,net_r=net,expectancy=net/n if n else None,
    per_opp_r=net/valid if valid else None,pf=w.sum()/-l.sum() if len(l) else np.inf if len(w) else np.nan,
    dd_closed=dd,dd_float=live,loss_streak=streak,mean_minutes=z.duration_min.mean(),exposure_minutes=durs,
    exposure=durs/sum((schedule(d)[2]-d*DAY)/M for d in days),days=len(days),days_zero=len(days)-z.day.nunique(),daily=n/len(days),
    best_week=wk.max(),weeks=len(wk),ex_best_week=net-wk.max(),largest_share=w.max()/w.sum() if len(w) else None,
    top3_share=w.nlargest(3).sum()/w.sum() if len(w) else None,ex_best_trade=net-z.net_r.max(),minlot_usd=z.net_min_usd.sum())
def evaluate():
 t=pd.read_csv(OUT/'trades.csv')
 r=pd.read_csv(OUT/'rejected_trades.csv')
 o=pd.read_csv(OUT/'opportunities.csv',usecols=['instrument','strategy','arm','period','reason'])
 require((t.day==t.exit_time//DAY).all(),'cruce de periodo')
 stats=tests(t);shock=stress(t);rows=[]
 cols=['instrument','strategy','arm']
 ops=o.groupby(cols)
 reject=r.groupby(cols+['scenario']);ts=t.groupby(cols+['scenario'])
 for (sym,k,a),g in ops:
  for mode in ('base','fixed','full'):
   key=(sym,k,a,mode)
   grp=ts.get_group(key) if key in ts.groups else t.iloc[:0]
   bad=reject.get_group(key) if key in reject.groups else r.iloc[:0]
   for p in ('A','B','S','AB'):
    ps=list(p)
    x=summarize(grp[grp.period.isin(ps)],g[g.period.isin(ps)],bad[bad.period.isin(ps)],[d for d in trading() if period(d) in p],mode)
    rows.append(dict(instrument=sym,strategy=k,arm=a,scenario=mode,period=p,**x))
 z=pd.DataFrame(rows)
 z.to_csv(OUT/'economic_results.csv',index=False)
 s=classify(z,stats,shock)
 print(s[['instrument','strategy','classification','a_r','b_r','base_r','sep_r','full_r','holm']].round(3).to_string(index=False))
 m=t[(t.arm=='base')&(t.scenario=='base')&t.complete]
 a=m.groupby(['instrument','strategy','day']).net_r.agg(['size','sum'])
 daygrid=pd.MultiIndex.from_product([I,ARMS,trading()],names=['instrument','strategy','day'])
 daily=a.reindex(daygrid,fill_value=0).reset_index()
 daily['date']=daily.day.map(date);daily['period']=daily.day.map(period)
 daily.to_csv(OUT/'actual_daily.csv',index=False)
 print('Holm',stats.holm.min(),len(stats),'filas',len(z))
