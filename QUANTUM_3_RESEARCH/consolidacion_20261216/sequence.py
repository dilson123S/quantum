"""Diagnóstico previo a la orden. Ningún indicador usa la cotización del fill."""
from book import *
from functools import lru_cache
@lru_cache(None)
def frame(s):return panel0(s).set_index('close_time')
def point(q,t,b,side):
 u,v,w=q;j=u.searchsorted(t)-1
 assert u[j]<t and t-u[j]<=M and b.close==(v[j]+w[j])/2
 return dict(momentum=side*b.mom3,er=b.er,cost=(w[j]-v[j])/b.atr,atr=b.atr,mid=b.close,last_ms=int(u[j]))
def seq(r):
 s=r['symbol'];o=r['origin'];t=r['request'];side=r['thesis'];f=frame(s);q=tape(s,o//DAY)
 h=f.loc[o]
 if t not in f.index or o-15*M not in f.index:return dict(note='missing_bar')
 b=point(q,o,h,side);a=point(q,t,f.loc[t],r['side'])
 u,v,w=q;i,j,k=u.searchsorted([o-15*M,o,t])
 assert i<=j<=k and u[k-1]<t<r['entry_ms']
 # Extremos secuenciales en los quince minutos de impulso. No se inventa una duración de swing K0.
 raw=(v[i:j]+w[i:j])/2
 z=side*raw;gain=z-np.minimum.accumulate(z);top=int(gain.argmax());low=int(z[:top+1].argmin())
 tm=np.r_[o,u[j:k]];mids=np.r_[b['mid'],(v[j:k]+w[j:k])/2]
 path=side*(mids-b['mid'])/h.atr
 dd=np.maximum.accumulate(path)-path; trough=int(dd.argmax());peak=int(path[:trough+1].argmax())
 fall=(tm[trough]-tm[peak])/M;rise=(t-tm[trough])/M
 jumps=np.sign(f.loc[o:t].close.diff().dropna().to_numpy());jumps=jumps[jumps!=0]
 room=(h.hi12 if r['side']>0 else h.lo12)
 extra=(w[k-1]-v[k-1])+r['fee']
 d=dict(id=r['id'],strategy=r['strategy'],symbol=s,period=period(o//DAY),origin_utc=iso(o),request_utc=iso(t),original_side=side,entry_side=r['side'],arm=r['arm'],change_direction=int(side!=r['side']),wait_minutes=(t-o)/M,has_sequence=int(t>o),label_net_r=r['net_r'],note='observable' if t>o else 'instantaneous')
 for p,x in [('A',a),('B',b)]:d.update({p+'_'+key:val for key,val in x.items()})
 d.update(C_impulse_duration_min=(u[i+top]-u[i+low])/M,C_impulse_atr=gain[top]/h.atr,C_depth_atr=dd[trough] if t>o else None,
  C_trough_min=(tm[trough]-o)/M if t>o else None,C_pullback_min=fall if t>o else None,C_speed_down=dd[trough]/fall if fall>0 else None,
  C_resume=(path[-1]-path[trough])/rise if rise>0 else None,C_turns=int((np.diff(jumps)!=0).sum()) if t>o else None,
  C_distance_atr=path[-1] if t>o else None,C_distance_ticks=mids[-1]-b['mid'] if t>o else None,
  C_room_net_atr=(r['side']*(room-mids[-1])-extra)/h.atr,C_proxy='pre-origin M5x3; prior 12-bar extreme minus spread + fee')
 return d
def auc(f,c):
 u=f.dropna(subset=[c]);win=u.label_net_r>0
 n=int(win.sum());m=len(u)-n
 if n*m==0:return (np.nan,0)
 return ((u[c].rank()[win].sum()-n*(n+1)/2)/(n*m),n*m)
def run():
 f=pd.concat([pd.read_csv(O/'portfolio_trades.csv'),pd.read_csv(O/'portfolio_rejections.csv').query("stage=='portfolio'")])
 g=pd.DataFrame([seq(r) for r in f.to_dict('records')])
 assert len(g)==134 and not g.id.isna().any() and (g.A_last_ms<=f.request.values).all()
 csv(g,'sequence_diagnostic')
 fields=['A_momentum','B_momentum','C_resume','A_er','B_er','A_cost','B_cost','C_impulse_duration_min','C_impulse_atr','C_depth_atr','C_trough_min','C_speed_down','C_turns','C_distance_atr','C_room_net_atr']
 u=g.dropna(subset=fields[:3])
 out=[]
 for p,w in [('AB',u),('A',u[u.period=='A']),('B',u[u.period=='B'])]:
  for tag,y in w.groupby('strategy'):
   for c in fields:
    val,pairs=auc(y,c)
    out.append(dict(sample=p,strategy=tag,feature=c,auc=val,pairs=pairs,valid=y[c].count(),wins=sum((y.label_net_r>0)&y[c].notna())))
 x=pd.DataFrame(out)
 csv(x,'sequence_ranks')
 x['num']=x.auc*x.pairs
 a=x.groupby(['sample','feature'])[['num','pairs']].sum()
 a['auc']=a.num/a.pairs
 csv(a.reset_index(),'sequence_summary')
 print(g.groupby('strategy').has_sequence.agg(['sum','count']))
 print(x[x.feature=='C_resume'][['sample','strategy','auc','valid']].to_string(index=False))
 print(a.auc.unstack()[fields[:3]])
