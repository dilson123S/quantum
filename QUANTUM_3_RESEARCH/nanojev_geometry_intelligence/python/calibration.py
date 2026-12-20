"""Predicciones económicas de validación. Sin tocar el calibrador V1."""
import numpy as np
def fits(x,y,w):
 x=np.asarray(x);y=np.asarray(y);w=w/w.sum();mx=w@x;my=w@y
 cov=w@((x-mx)*(y-my));var=w@((x-mx)**2)
 for name,k in [('linear',0),('regularized',.1)]:
  slope=cov/(var+k) if var+k>1e-12 else 0.
  yield name,my-mx*slope,slope
def errors(p,y):
 from scipy.stats import spearmanr
 err=p-y
 return dict(mae=float(np.abs(err).mean()),rmse=float(np.sqrt((err**2).mean())),rho=float(spearmanr(p,y).statistic) if np.std(p)>1e-9 and np.std(y)>1e-9 else None)
