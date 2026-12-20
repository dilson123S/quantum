"""Inspect permissions or apply an offline, owner-signed authorization to the local journal."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time
from evolution22.status import ROOT,readonly
from .authority import apply_grant,setup
from .experience import DB


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=["status","apply"])
    parser.add_argument("--request",type=Path)
    args=parser.parse_args()
    with closing(sqlite3.connect(DB)) as db:
        setup(db);db.commit()
        if args.command=="apply":
            if not args.request:parser.error("--request required")
            request=json.loads(args.request.read_text(encoding="utf-8"))
            # Trust anchor is deliberately outside the model's work directory.
            public=Path(os.environ["LOCALAPPDATA"])/"QuantumOwner"/"approval_ed25519.pub"
            with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as ledger:
                account=str(ledger.execute("select login from authority where id=1").fetchone()[0])
            apply_grant(db,request["document"],request["signature"],public,account=account,
                        now=time.time_ns()//1_000_000,review=request.get("review",{}))
        print(json.dumps(db.execute("select ai,level,model,until_ms from permissions order by ai").fetchall()))

if __name__=="__main__":main()
