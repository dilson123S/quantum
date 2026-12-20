from common import I
import numpy as np
def quote(b,a,stress):
 if not stress:return b,a
 extra=(a-b+3)//4
 return b-extra,a+extra
def costs(sym,stress):
 return (3000 if stress else 1000,int(stress),I[sym]['fee_ticks']*(1.5 if stress else 1.))
def measures(side,entry,sl,tp,b,a,slip,fee):
 w=side*(entry-sl);v=side*(tp-entry)
 return dict(stop_distance=w,available_reward=abs(tp-entry),estimated_cost=a-b+fee+2*slip,
   relative_cost=(a-b+fee+2*slip)/w if w>0 else None,available_rr=(v-fee-slip)/(w+fee+slip) if w>0 else None)
