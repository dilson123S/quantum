from pathlib import Path
import sys,os
sys.path.insert(0,str(Path(__file__).resolve().parent))
for n in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'):os.environ[n]='1'
from base import *
def run():
 guard();room();freeze();verify_old()
 name=sys.argv[1]
 if name=='parity':
  import parity
  return parity.run()
 signed()
 if name=='test':
  import unittest
  w=unittest.defaultTestLoader.discover(str(L/'tests'))
  if not unittest.TextTestRunner(verbosity=2).run(w).wasSuccessful():raise SystemExit(1)
 else:
  check(name in ('audit','experiment','statistics02','portfolio','deliver','crosscheck'),'etapa')
  __import__(name).run()
if __name__=='__main__':run()
