"""Loopback HTTP adapter for the local Quantum read models."""
from contextlib import closing
from functools import lru_cache
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json,mimetypes,os,re,sqlite3,threading,time
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from . import access

STATIC=Path(__file__).resolve().parent/"static"
PORT=8765
INTEL={"brain","memory","research","reports","assistant"}
DATA={"overview","experiences","experience","market","terminal","performance","health","strategies","risk","activity","radar",
      "adaptive","autopsy","adaptive-case","decisions","multimarket","crypto26","synthetic26","weekend26","cryptoalpha"}
MUTEX=threading.Lock()
PRIVATE={"login","account_login","account_id","account_number","password","api_key","secret","access_token","token","email"}
def safe(obj):
    if isinstance(obj,dict):return {k:safe(v) for k,v in obj.items() if str(k).lower() not in PRIVATE}
    if isinstance(obj,(list,tuple)):return [safe(v) for v in obj]
    if isinstance(obj,str):
        obj=re.sub(r"(?i)[a-z]:[\\/](?:users[\\/][^\s/\\]+[\\/])?[^\n\t\"<>|]*","[ruta local]",obj)
        return obj
    if isinstance(obj,float) and not (-float("inf")<obj<float("inf")):return None
    return obj

@lru_cache(maxsize=128)
def payload(name,params,epoch):
    if name=="presentation":
        from .presentation import slide
        return json.dumps(safe(slide(dict(params).get("slide","overview"))),allow_nan=False,ensure_ascii=False,default=str).encode()
    from . import adaptive
    query = dict(params)
    from . import multimarket
    if name=="cryptoalpha":
        from . import crypto_alpha
        result=crypto_alpha.page(query)
    elif name in multimarket.VIEWS:
        result=multimarket.page(name,query)
    elif name == "adaptive-case":
        readers = {"evolution24_live":adaptive.live_detail, "evolution24_history":adaptive.historical_detail}
        result = readers[query["source"]](query["id"])
    elif name in {"adaptive","autopsy","decisions"}:
        readers = {"adaptive":adaptive.adaptive, "autopsy":adaptive.autopsies, "decisions":adaptive.decisions}
        result = readers[name](query)
    else:
        if name in INTEL:from . import intel as model
        else:from . import data as model
        result=model.dispatch(name,query)
        if name == "strategies":
            _, scenarios = adaptive.economics()
            result["sections"] = {"Resultados por estrategia, instrumento, régimen y capital · replay histórico":
                                  adaptive.strategy_groups(scenarios,query), **result["sections"]}
        if name == "research" and not query.get("id"):
            result["sections"] = adaptive.research_sections()
    if name in ("risk","research","brain","radar") and (multimarket.OUT/"heartbeat.json").exists():
        result.setdefault("sections",{}).update(multimarket.sections(name))
    return json.dumps(safe(result),allow_nan=False,ensure_ascii=False,default=str).encode()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def send(self,status,content=b"",kind="application/json; charset=utf-8",cookie=None):
        self.send_response(status)
        for k,v in {"Content-Type":kind,"Content-Length":str(len(content)),"Cache-Control":"no-store",
            "X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer","X-Frame-Options":"DENY",
            "Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"} .items():self.send_header(k,v)
        if cookie:self.send_header("Set-Cookie",cookie)
        self.end_headers();self.wfile.write(content)
    def reply(self,obj,status=200,cookie=None):
        self.send(status,json.dumps(obj,ensure_ascii=False,allow_nan=False).encode(),cookie=cookie)
    def host_ok(self):
        return self.headers.get("Host") in {f"127.0.0.1:{PORT}",f"localhost:{PORT}"}
    def session(self):
        c=SimpleCookie();c.load(self.headers.get("Cookie",""))
        return c["qcc"].value if "qcc" in c else ""
    def do_GET(self):
        if not self.host_ok():return self.reply({"error":"Host no válido"},403)
        url=urlsplit(self.path);name=url.path.removeprefix("/api/")
        try:
            if url.path=="/api/session":return self.reply({"role":access.role(self.session())})
            if url.path=="/api/control-log":
                r=access.role(self.session())
                if r=="viewer":raise PermissionError
                with closing(access.db()) as c:return self.reply({"rows":c.execute("select * from audit order by rowid desc limit 40").fetchall()})
            if url.path.startswith("/api/") and name in INTEL|DATA|{"presentation"}:
                if len(url.query)>3000:raise ValueError
                params=tuple(sorted((k,v[0]) for k,v in parse_qs(url.query,max_num_fields=24).items()))
                return self.send(200,payload(name,params,int(time.time())//(10 if name in INTEL else 3)))
            rel="index.html" if url.path=="/" else url.path.removeprefix("/static/") if url.path.startswith("/static/") else ""
            if not re.fullmatch(r"[a-zA-Z0-9_-]+\.(html|js|css|png|woff2|ico|svg)",rel) or not (STATIC/rel).is_file():
                return self.reply({"error":"Recurso inexistente"},404)
            typ=mimetypes.guess_type(rel)[0] or "application/octet-stream"
            self.send(200,(STATIC/rel).read_bytes(),typ+("; charset=utf-8" if rel.endswith(("js","css","html")) else ""))
        except PermissionError:self.reply({"error":"Acceso denegado"},403)
        except (ValueError,KeyError,IndexError):self.reply({"error":"Consulta inválida o sin cobertura"},400)
        except Exception:self.reply({"error":"Fuente no disponible"},503)
    def do_POST(self):
        if not self.host_ok() or self.headers.get("Origin")!="http://"+self.headers["Host"] or self.headers.get("Content-Type","").split(";")[0]!="application/json":
            return self.reply({"error":"Origen no válido"},403)
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<4096:raise ValueError
            obj=json.loads(self.rfile.read(length));session=self.session()
            if not isinstance(obj,dict):raise ValueError
            if self.path=="/api/login":
                token=access.login(obj["code"])
                return self.reply({"role":access.role(token)},cookie=f"qcc={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=900")
            if self.path=="/api/logout":
                with closing(access.db()) as c,c:c.execute("delete from sessions where hash=?",(access.digest(session),))
                return self.reply({"role":"viewer"},cookie="qcc=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")
            if self.path=="/api/prepare":return self.reply(access.prepare(session,obj["action"]))
            if self.path=="/api/execute":
                with MUTEX:return self.reply(access.execute(session,obj["action"],obj["nonce"],obj["phrase"]))
            self.reply({"error":"Recurso inexistente"},404)
        except PermissionError:self.reply({"error":"Permiso, confirmación o código inválido"},403)
        except (TypeError,ValueError,KeyError):self.reply({"error":"Validación fallida. Consulte la cuenta y el coordinador."},400)
        except Exception:self.reply({"error":"Solicitud sin confirmar; consulte reconciliación antes de reintentar."},503)

def sample_equity():
    from .data import read,chart
    while True:
        try:chart(read("evolution/results/observer.json"))
        except (OSError,ValueError,KeyError,sqlite3.Error):pass
        time.sleep(30)

if __name__=="__main__":
    service=ThreadingHTTPServer(("127.0.0.1",PORT),Handler)
    threading.Thread(target=sample_equity,daemon=True).start()
    service.serve_forever()

