def clv(z):
 w=z.high-z.low
 return ((z.close-z.low)/w).mask(w==0,.5)
def deviation(x,n=20):
 a=x.rolling(n).mean();s=x.rolling(n).std(ddof=0)
 return a,s,(x-a)/s.where(s>0)
