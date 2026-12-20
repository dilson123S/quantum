"""Embudo original. Las etiquetas quedan fijadas antes de medir caminos."""
from base import *
def label(reason,z,r):
 if reason in ('origin_broken','too_deep'):return 'technical','over_60'
 if reason=='expired':return 'technical','under_25' if z['depth']<.25 else 'no_confirmation'
 if reason=='geometry':
  w=r['stop_distance']/r['atr']
  check(w<.6 or w>2,w)
  return 'economic','geometry_low' if w<.6 else 'geometry_high'
 return {'cost':'economic','filled':'execution','coverage':'data','session':'operational','occupied':'operational','no_quote':'data'}[reason],reason
def paths(o,q):
 t,b,a=q;s=o['side'];sym=o['instrument'];t0=o['resolved'];u=o['atr_origin']
 j=t.searchsorted(t0+1000);end=schedule(o['day'])[2]
 no=j==len(t) or t[j]>t0+5000
 for h in (30,60,90):
  w={k:o[k] for k in ('opportunity_id','category','group','instrument','period','side','resolved','atr_origin')}
  w.update(minutes=h,covered=False)
  if no:w['quality']='no_quote'
  elif t[j]+h*M>=end:w['quality']='session'
  else:
   i=np.searchsorted(t,t[j]+np.arange(1,h+1)*M);k=i[-1]
   if k>=len(t) or t[k]>=end or np.diff(t[j:k+1]).max(initial=0)>M:w['quality']='gap'
   else:
    y=b if s>0 else a;px=a[j] if s>0 else b[j];fee=I[sym]['fee_ticks']
    net=s*(y[j:k+1]-px)-fee;gross=s*(a[k]+b[k]-a[j]-b[j])/2
    def first(cond):
     hits=np.flatnonzero(cond)
     if len(hits):return (t[j+hits[0]]-t[j])/1000
    tp=first(s*(y[j:k+1]-px)>=1.5*u);sl=first(s*(y[j:k+1]-px)<=-u)
    w.update(covered=True,quality='ok',entry_ms=t[j],end_ms=t[k],entry_px=px,exit_px=y[k],fee_ticks=fee,
      gross_ticks=gross,net_ticks=net[-1],gross_atr=gross/u,net_atr=net[-1]/u,mfe_atr=max(0,net.max())/u,mae_atr=max(0,-net.min())/u,
      persistence=(net[i-j]>0).mean(),to_target_s=tp,to_stop_s=sl,
      first='none' if tp==sl==None else 'SL' if tp is None or sl is not None and sl<tp else 'TP')
  yield w
def run():
 o=src('opportunities').query("period!='S'");sig=src('signals').query("period!='S'")
 tr=old('transitions');tr=tr[(tr.scenario=='base')&tr.opportunity_id.isin(sig.opportunity_id)].groupby('opportunity_id')
 f=src('trades').query("period!='S' and scenario=='base'")
 r=src('rejected_trades').query("period!='S' and scenario=='base'")
 ledger=pd.concat([r,f]).set_index('opportunity_id').to_dict('index')
 check(len(o)==1487 and set(ledger)==set(sig.opportunity_id)==set(tr.groups),'traza')
 out=[]
 for sym,oo in o.groupby('instrument'):
  atr=pd.read_csv(C/(sym+'.csv.gz'),usecols=['close_time','atr'],float_precision='round_trip').set_index('close_time').atr
  for row in oo.to_dict('records'):
   key=row['opportunity_id'];z=json.loads(row['final_setup']);x=ledger.get(key,{})
   cause=row['reason'] if not x else ('filled' if x['status']=='CLOSED' else x['reason'])
   typ,cat=label(cause,z,x)
   terminal=tr.get_group(key).sort_index().iloc[-1].transition if x else 'CANCELLED'
   check(terminal==('CANCELLED' if not x else 'CLOSED' if cause=='filled' else 'REJECTED'),key)
   cut=row['timestamp']
   if pd.notna(x.get('entry_time')):cut=int(x['entry_time'])
   elif cause=='no_quote':cut+=5000
   out.append({**{k:row[k] for k in ['opportunity_id','instrument','period','day','setup','timestamp','session']},
    'side':z['direction'],'resolved':cut,'atr_origin':atr[row['setup']],'trigger':bool(x),'depth':z.get('depth'),
    'cause':cause,'group':typ,'category':cat,'six_bar_expiration':cause=='expired','terminal':terminal,
    'stop_atr':x.get('stop_distance',np.nan)/x.get('atr',np.nan),'relative_cost':x.get('relative_cost'),'actual_sim_r':x.get('net_r')})
 save(out,'impulse_funnel')
 rows=[]
 for o in out:rows.extend(paths(o,tape(o['instrument'],o['day'])))
 save(rows,'rejected_path_analysis')
 a=pd.DataFrame(rows)
 y=a.groupby(['category','minutes']).agg(n=('covered','size'),valid=('covered','sum'),gross_atr=('gross_atr','mean'),net_atr=('net_atr','mean'),mfe=('mfe_atr','mean'),mae=('mae_atr','mean'),persistence=('persistence','mean'),tp_first=('first',lambda x:(x=='TP').sum()),sl_first=('first',lambda x:(x=='SL').sum()),tp_s=('to_target_s','median'),sl_s=('to_stop_s','median')).reset_index()
 y['share']=y.n/1487
 save(y,'path_summary')
 print(y[y.minutes==60].to_string(index=False))
