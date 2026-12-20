"""Mismos multiplicadores semanales para todos los instrumentos y controles."""
from common import *
import numpy as np
from data.session_calendar import trading,period
def week(d):return int(d)-date(d).weekday()
def blocks(p='AB'):
 return sorted({week(d) for d in trading() if period(d) in p})
def weights(k,n=E['replicas'],seed=E['seed']):
 return np.random.default_rng(seed).multinomial(k,[1/k]*k,size=n)
def bundle(t,w):
 y=t.groupby(t.day.map(week)).net_r.agg(['sum','size']).reindex(w,fill_value=0)
 return y['sum'].values.astype(float),y['size'].values.astype(float)
def estimate(amount,count,W):
 total=W@amount;n=W@count
 good=n>0
 point=amount.sum()/count.sum() if count.sum() else None
 lo,hi=np.quantile(total[good]/n[good],[.025,.975]) if any(good) else (None,None)
 centered=W@(amount-amount.mean())
 p=(1+np.sum(centered>=amount.sum()-1e-12))/(len(W)+1) if count.sum() else 1.
 effective=count.sum()**2/(count@count) if count.sum() else 0
 return dict(estimate=point,low=lo,high=hi,p=p,blocks=len(count),active_blocks=int((count>0).sum()),kish=effective,replicates=len(W),defined=int(good.sum()))
