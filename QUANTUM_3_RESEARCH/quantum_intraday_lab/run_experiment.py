"""Ejecutar desde la raíz del laboratorio con python -I -B."""
import sys,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
def main():
 require(sys.flags.isolated and sys.dont_write_bytecode and __debug__,'usar -I -B')
 os.chdir(ROOT)
 os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
 guard();room();locked()
 cmd=sys.argv[1]
 if cmd=='freeze':
  d=isolation()
  print(hashfile('preregistro.json'),d)
  write(OUT/'isolation.json',d)
 elif cmd=='prepare':
  from data.bar_builder import prepare
  prepare()
 elif cmd=='test':
  import unittest
  parts=sys.argv[2:] or ['test_*.py']
  suite=unittest.TestSuite(unittest.defaultTestLoader.discover('tests',pattern=p) for p in parts)
  if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():sys.exit(1)
 elif cmd=='census':
  from strategies.base_strategy import census
  census()
 elif cmd=='economy':
  from simulation.position_engine import experiment
  experiment()
 elif cmd=='statistics':
  from validation.walk_forward import evaluate
  evaluate()
 elif cmd=='portfolio':
  from simulation.portfolio_engine import simulate
  simulate()
 elif cmd=='reports':
  from reports.economic_report import report
  report()
 else:raise ValueError(cmd)
if __name__=='__main__':main()
