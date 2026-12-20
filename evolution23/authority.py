"""Individual, fail-closed permissions. This module has no order transport."""
import base64
import hashlib
import json
import sqlite3
import time
from pathlib import Path

LEVELS={"entry":{0,1,2,3},"context":{0,1,2,3},"exit":{0,1,4}}
NAMES={0:"observación",1:"recomendación registrada",2:"veto o reducción",3:"selección autorizada",4:"gestión protegida"}


def setup(db):
    db.execute("""create table if not exists permissions(ai text primary key,level integer not null,
        model text,account text,until_ms integer)""")
    db.execute("""create table if not exists permission_events(digest text primary key,at_ms integer,
        ai text,old_level integer,new_level integer,document text)""")
    db.executemany("insert or ignore into permissions(ai,level) values(?,1)",[(k,) for k in LEVELS])


def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def apply_grant(db,document,signature,public_key,*,account,now,review):
    """Offline owner-signed change. The deployment's trusted public key is provisioned separately."""
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    key=load_pem_public_key(public_key.read_bytes())
    if not isinstance(key,Ed25519PublicKey):raise ValueError("expected Ed25519 owner key")
    body=canonical(document)
    key.verify(base64.b64decode(signature,validate=True),body)
    ai=document["ai"];level=document["level"]
    if type(level) is not int or level not in LEVELS.get(ai,{}):raise ValueError("incompatible role")
    if not (document["server"]=="Deriv-Demo" and document["account"]==account and
            document["issued_ms"]<=now<document["until_ms"] and document["model"]):
        raise ValueError("invalid scope or validity")
    if level>1 and not (review.get("decision")=="qualified" and review.get("origin")=="prospective"
        and review.get("ai")==ai and review.get("model")==document["model"]
        and review.get("incremental_net_usd",0)>0 and review.get("incremental_lower_usd",0)>0
        and review.get("guardian_passed") is True and review.get("deterioration") is False
        and document["review_sha256"]==hashlib.sha256(canonical(review)).hexdigest()):
        raise ValueError("insufficient prospective review")
    with db:
        db.execute("begin immediate")
        old=db.execute("select level from permissions where ai=?",(ai,)).fetchone()[0]
        latest=db.execute("select max(at_ms) from permission_events where ai=?",(ai,)).fetchone()[0]
        if latest is not None and document["issued_ms"]<=latest:raise ValueError("stale authorization")
        db.execute("insert into permission_events values(?,?,?,?,?,?)",(hashlib.sha256(body).hexdigest(),
                   document["issued_ms"],ai,old,level,body.decode()))
        db.execute("update permissions set level=?,model=?,account=?,until_ms=? where ai=?",
                   (level,document["model"],account,document["until_ms"],ai))


def gate(db,ai,model,requested,*,demo,server,account,guardian_ok,now,authorized=(),
         original_risk=None,remaining_risk=None,side=None,old_stop=None,new_stop=None):
    if ai not in LEVELS or not demo or server!="Deriv-Demo" or not guardian_ok:return "DENY"
    row=db.execute("select level,model,account,until_ms from permissions where ai=?",(ai,)).fetchone()
    if not row:return "DENY"
    level,version,login,expiry=row
    if level>1 and (version!=model or login!=account or not expiry or now>=expiry):level=1
    if requested=="OBSERVE":return "ALLOW"
    if requested=="RECOMMEND" and level>=1:return "ALLOW"
    if level in (2,3) and requested=="VETO":return "ALLOW"
    if level in (2,3) and requested=="REDUCE" and original_risk and remaining_risk is not None and 0<=remaining_risk<original_risk:return "ALLOW"
    if level==3 and isinstance(requested,tuple) and len(requested)==2 and requested[0]=="SELECT" and requested[1] in authorized:return "ALLOW"
    if level==4 and requested=="CLOSE":return "ALLOW"
    if level==4 and requested=="TIGHTEN" and side in (1,-1) and old_stop and new_stop and min(old_stop,new_stop)>0 and side*(new_stop-old_stop)>0:return "ALLOW"
    return "DENY"


def advisory_allowed(ai,model,account):
    """Only the recommendation capability is wired into the deployed observer."""
    from contextlib import closing
    from evolution22.status import readonly
    from .experience import DB
    if not account:return False
    with closing(readonly(DB)) as db:
        return gate(db,ai,model,"RECOMMEND",demo=account.trade_mode==0,server=account.server,
                    account=str(account.login),guardian_ok=True,now=time.time_ns()//1_000_000)=="ALLOW"
