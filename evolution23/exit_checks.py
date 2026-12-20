"""Offline only: exercise advisory persistence, unknown scope, cutoff and protection."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pandas as pd

from . import exit_selector as selector


def main():
    bars=pd.DataFrame(dict(close=np.arange(60.)+110,high=np.arange(60.)+111,low=np.arange(60.)+109),
                      index=pd.date_range("2026-11-01",periods=60,freq="15min",tz="UTC"))
    args=dict(symbol="USDJPY",arm=selector.CORE[-1],side=1,entry_ms=bars.index[-3].value//1_000_000,
              entry=160.,original_stop=157.,stop=157.,target=180.,mark=169.,peak_r=3.,elapsed_fraction=.1,
              bars=bars,tick_size=.01,minimum_distance=.02)
    matrix=np.zeros((4,6))
    matrix[0,1]=1
    model=dict(cutoff_ms=args["entry_ms"]-1,arms={args["arm"]:dict(coefficients=matrix.tolist())},version="test")
    with TemporaryDirectory() as tmp, patch.object(selector,"MODEL",Path(tmp)/"model.json"):
        selector.MODEL.write_text(json.dumps(model))
        first=selector.advisory(**args)
        assert first["policy"]=="protect" and first["action"]=="TIGHTEN"
        assert args["entry"] <= first["stop"] < args["mark"]
        assert selector.advisory(**(args|dict(arm="uncovered")))["policy"]=="baseline"
        model["cutoff_ms"]+=99
        selector.MODEL.write_text(json.dumps(model))
        assert selector.advisory(**args)["policy"]=="baseline"
        loaded=json.loads(json.dumps(first))
        after=selector.advisory(**args,previous=loaded)
        assert after["policy"]==first["policy"] and after["stop"]==first["stop"] and after["action"]=="HOLD"
        terminal=selector.advisory(**args,previous=loaded|dict(shadow_closed=True))
        assert terminal["action"]=="HOLD" and terminal["shadow_closed"]
        model["cutoff_ms"]=0
        selector.MODEL.write_text(json.dumps(model))
        short=selector.advisory(**(args|dict(side=-1,original_stop=173.,stop=173.,mark=150.,target=120.)))
        assert short["action"]=="TIGHTEN" and 150.<short["stop"]<160.
    print("advisory checks passed")


if __name__=="__main__":
    main()
