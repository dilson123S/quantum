"""Bloqueo explícito del entrenamiento condicionado. No hay artefactos neuronales nuevos."""
import json
from pathlib import Path
f=Path(__file__).resolve().parents[1]/'results'/'gate.json'
g=json.loads(f.read_bytes())
if not g['authorise_head']: print('NO ENTRENAR',g['reason'])
else: raise RuntimeError('La fase condicionada requiere un estudio independiente nuevo.')
