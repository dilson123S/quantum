"""Short-lived local operator capabilities, confirmations and append-only action audit."""
from contextlib import closing
import argparse, hashlib, json, os, secrets, sqlite3, subprocess, sys, time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
STORE=Path(os.environ["LOCALAPPDATA"])/"QuantumCommandCenter"/"access.sqlite3"
RULES={"reconcile":("operator","CONSULTAR RECONCILIACIÓN"),"block":("operator","BLOQUEAR ENTRADAS"),
       "shutdown":("owner","DETENER DE FORMA SEGURA"),"flatten":("owner","CERRAR POSICIONES DEMO")}
def digest(value):return hashlib.sha256(value.encode()).hexdigest()
def db():
    STORE.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(STORE,timeout=4)
    c.executescript("""create table if not exists grants(hash text primary key,role text,expires real);
    create table if not exists sessions(hash text primary key,role text,expires real);
    create table if not exists confirmations(hash text primary key,session text,action text,expires real);
    create table if not exists audit(at real,role text,action text,result text);""")
    return c

def issue(role):
    if role not in ("operator","owner"):raise ValueError("role")
    value=secrets.token_urlsafe(32)
    with closing(db()) as c,c:
        c.execute("delete from grants where expires<=?",(time.time(),))
        c.execute("insert into grants values(?,?,?)",(digest(value),role,time.time()+120))
        c.execute("insert into audit values(?,?,?,?)",(time.time(),role,"local_login_code","issued"))
    return value

def login(code):
    with closing(db()) as c,c:
        c.execute("begin immediate")
        row=c.execute("select role from grants where hash=? and expires>?",(digest(code),time.time())).fetchone()
        if not row:raise PermissionError
        token=secrets.token_urlsafe(32)
        c.execute("delete from grants where hash=?",(digest(code),))
        c.execute("insert into sessions values(?,?,?)",(digest(token),row[0],time.time()+900))
        c.execute("insert into audit values(?,?,?,?)",(time.time(),row[0],"session","authenticated"))
        return token

def role(token):
    with closing(db()) as c:
        row=c.execute("select role from sessions where hash=? and expires>?",(digest(token),time.time())).fetchone()
        return row[0] if row else "viewer"

def require(token,action):
    current=role(token)
    if action not in RULES or current not in ("owner",RULES[action][0]):raise PermissionError
    return current

def prepare(token,action):
    require(token,action)
    nonce=secrets.token_urlsafe(24)
    with closing(db()) as c,c:
        c.execute("insert into confirmations values(?,?,?,?)",(digest(nonce),digest(token),action,time.time()+60))
    return dict(nonce=nonce,phrase=RULES[action][1])

def account():
    import MetaTrader5 as mt
    from .broker import lock
    from evolution.demo_live import authority,LIVE_DB
    with lock:
        if not mt.initialize(timeout=5000):raise ValueError("MT5 desconectado")
        try:
            with closing(sqlite3.connect(LIVE_DB.resolve().as_uri()+"?mode=ro",uri=True)) as c:
                c.row_factory=sqlite3.Row
                authority(c,mt,execution=False)
        finally:mt.shutdown()

def route(action):
    account()
    from evolution.demo_live import open_live,latch
    if action=="flatten":
        # Only latch the existing request; the independent coordinator reconciles and sends.
        with closing(open_live()) as c,c:
            c.executemany("insert or ignore into controls values(?,?)",[("stop","latched"),("flatten","latched")])
        return {"result":"Solicitud registrada. Confirmación de MT5 pendiente."}
    if action=="block":
        with closing(open_live()) as c:latch(c)
        return {"result":"Nuevas entradas bloqueadas."}
    args=["evolution.supervisor","shutdown"] if action=="shutdown" else ["evolution.demo_live","reconcile"]
    p=subprocess.run([sys.executable,"-B","-m",*args],cwd=ROOT,capture_output=True,timeout=30)
    if p.returncode:raise ValueError("El coordinador no confirmó la solicitud")
    if action=="reconcile":return {"result":"Reconciliación completada","registros":len(json.loads(p.stdout))}
    return {"result":"Detención segura solicitada."}

def execute(token,action,nonce,phrase):
    r=require(token,action)
    with closing(db()) as c:
        with c:
            if phrase!=RULES[action][1] or not c.execute("delete from confirmations where hash=? and session=? and action=? and expires>?",
                    (digest(nonce),digest(token),action,time.time())).rowcount:raise PermissionError
            row=c.execute("insert into audit values(?,?,?,?)",(time.time(),r,action,"requested")).lastrowid
        try:result=route(action)
        except Exception:
            with c:c.execute("insert into audit values(?,?,?,?)",(time.time(),r,action,f"unconfirmed #{row}"))
            raise
        with c:c.execute("insert into audit values(?,?,?,?)",(time.time(),r,action,f"acknowledged #{row}"))
        return result

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("role",choices=["owner","operator"])
    print(issue(p.parse_args().role))
