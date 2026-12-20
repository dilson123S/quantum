import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
from transport import bench,tempfile
room()
with tempfile.TemporaryDirectory(dir=W,ignore_cleanup_errors=True) as tmp:
 summary,logs=bench('WAL_Event','WAL','event',Path(tmp))
 write('combined_summary.csv',[summary])
 write('combined_trace.csv',logs)
 for mode in ('DELETE','WAL'):
  nm=mode+'_Kernel'
  summary,logs=bench(nm,mode,'kernel',Path(tmp))
  write(nm+'_summary.csv',[summary]);write(nm+'_trace.csv',logs)
