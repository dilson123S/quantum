import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
import sqlite3
db=sqlite3.connect((V/'live/stream.sqlite').as_uri()+'?mode=ro',uri=True)
db.execute('pragma query_only=on')
for k in ("select t,j,available-t,sealed-t,commit_ms,payload from forecasts join timing using(t) order by t desc limit 1","select book,ref,stamp-request,spec from choices where book='P3' order by request desc limit 1","select * from issues order by 1 desc limit 1"):
 r=db.execute(k).fetchone()
 print(r)
for r in db.execute("select book,ref,request,action from choices where book in ('Hybrid','P3') and action='propose' order by request desc limit 4"):print(r)

