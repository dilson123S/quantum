"""SQLite constraints in an isolated database, without importing the running observer."""
import ast,sqlite3,time,tempfile
from pathlib import Path
V=Path(__file__).resolve().parent
module=ast.parse((V/'observer03.py').read_text('utf8'))
with tempfile.TemporaryDirectory(dir=V/'scratch') as name:
 ctx=dict(D=Path(name),now=lambda:time.time_ns()//1000000,sqlite3=sqlite3)
 node=next(n for n in module.body if isinstance(n,ast.FunctionDef) and n.name=='open_db')
 exec(compile(ast.Module(body=[node],type_ignores=[]),'<schema>','exec'),ctx)
 c=ctx['open_db']()
 sql='insert into forecasts values (1,1000,0,25,1100,1300,"h","v","[]")'
 c.execute(sql);c.commit()
 for v in [sql,sql.replace('(1,','(2,').replace('1300','2000'),sql.replace('(1,','(3,').replace('1300','1099'),'update forecasts set sealed=1100','delete from forecasts']:
  try:c.execute(v)
  except sqlite3.IntegrityError:c.rollback()
  else:raise AssertionError(v)
 c.close()
 c=ctx['open_db']();assert c.execute('select count(*) from forecasts').fetchone()==(1,);c.close()
 print('PASS immutable schema, strict sealing, unique and durable keys')

