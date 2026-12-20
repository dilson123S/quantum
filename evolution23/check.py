"""Offline authority and recovery checks; uses no broker transport."""
import base64
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from contextlib import closing
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from cryptography.exceptions import InvalidSignature
from .authority import canonical,gate,apply_grant
from .experience import initialize,sync


def check():
    with TemporaryDirectory() as tmp:
        root=Path(tmp);path=root/"test.sqlite3"
        key=Ed25519PrivateKey.generate()
        pub=root/"owner.pub"
        pub.write_bytes(key.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        opts=dict(demo=True,server="Deriv-Demo",account="demo-test",guardian_ok=True,now=5)
        review=dict(decision="qualified",origin="prospective",ai="exit",model="test",incremental_net_usd=3,
                    incremental_lower_usd=.1,guardian_passed=True,deterioration=False)
        doc=dict(account="demo-test",server="Deriv-Demo",ai="exit",model="test",level=4,
                 issued_ms=2,until_ms=20,review_sha256=hashlib.sha256(canonical(review)).hexdigest())
        sig=base64.b64encode(key.sign(canonical(doc))).decode()
        with closing(sqlite3.connect(path)) as db:
            initialize(db)
            for role in ("entry","exit","context"):
                assert gate(db,role,"test","RECOMMEND",**opts)=="ALLOW"
                assert gate(db,role,"test","CLOSE",**opts)=="DENY"
            try:apply_grant(db,dict(doc,model="tampered"),sig,pub,account="demo-test",now=5,review=review)
            except InvalidSignature:pass
            else:raise AssertionError("tampered grant")
            apply_grant(db,doc,sig,pub,account="demo-test",now=5,review=review)
            assert gate(db,"exit","test","TIGHTEN",side=1,old_stop=10,new_stop=11,**opts)=="ALLOW"
            assert gate(db,"exit","test","TIGHTEN",side=-1,old_stop=10,new_stop=11,**opts)=="DENY"
            for patch in (dict(demo=False),dict(server="real"),dict(account="other"),dict(now=21),dict(guardian_ok=False)):
                assert gate(db,"exit","test","CLOSE",**(opts|patch))=="DENY"
            assert gate(db,"exit","other","CLOSE",**opts)=="DENY"
            assert gate(db,"exit","test","SEND",**opts)=="DENY"
            try:apply_grant(db,doc,sig,pub,account="demo-test",now=5,review=review)
            except ValueError:pass
            else:raise AssertionError("repeated authorization")
            doc.update(level=1,issued_ms=6)
            apply_grant(db,doc,base64.b64encode(key.sign(canonical(doc))).decode(),pub,account="demo-test",now=7,review={})
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("select count(*) from permission_events").fetchone()[0]==2
            assert gate(db,"exit","test","CLOSE",**opts)=="DENY"
    print("PASS: separate permissions, signatures, account, expiry, guardian, protection, rollback and restart.")
if __name__=="__main__":check()
