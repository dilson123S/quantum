"""Compare model predictions on the recorded chronological test window."""
from __future__ import annotations

import hashlib
import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import json
import numpy as np
import pandas as pd
import torch

from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from ml.features import sequence_matrix
from ml.torch_predictor import PyTorchPredictor


def run_benchmark(
    dataset_path: str = "data/ml_dataset.csv",
    model_path: str = "data/torch_model_bot_d.pt",
    threshold: float = 0.52,
) -> dict:
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("Threshold must be between 0 and 1")
    predictor = PyTorchPredictor(model_path=model_path, device="cpu")
    if not predictor.is_ready or not predictor.test_start:
        raise ValueError("A checkpoint with a recorded chronological test window is required")
    with open(dataset_path, "rb") as dataset:
        if hashlib.sha256(dataset.read()).hexdigest() != predictor.dataset_sha256:
            raise ValueError("Dataset hash differs from the checkpoint evaluation dataset")
    df = pd.read_csv(dataset_path)
    times = pd.to_datetime(df["time"], utc=True)
    df_test = df.loc[times >= pd.Timestamp(predictor.test_start)]
    if df_test.empty:
        raise ValueError("No test rows in the recorded test window")
    y_true = df_test["label" if "label" in df_test else "target"].to_numpy()
    features = sequence_matrix(df_test, predictor.features, predictor.sequence_length)
    if predictor.mean is not None and predictor.std is not None:
        features = (features - predictor.mean) / predictor.std
    with torch.no_grad():
        probs = predictor.model(torch.from_numpy(features))["success_prob"].numpy().ravel()
    selected = probs >= threshold

    return {
        "test_start": predictor.test_start,
        "test_samples": len(y_true),
        "baseline_label_rate": float(y_true.mean()),
        "roc_auc": float(roc_auc_score(y_true, probs)) if len(np.unique(y_true)) == 2 else None,
        "average_precision": float(average_precision_score(y_true, probs)) if y_true.any() else None,
        "brier_score": float(brier_score_loss(y_true, probs)),
        "threshold": threshold,
        "coverage": float(selected.mean()),
        "selected_label_rate": float(y_true[selected].mean()) if selected.any() else None,
        "rejected_label_rate": float(y_true[~selected].mean()) if (~selected).any() else None,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset_path")
    parser.add_argument("model_path")
    parser.add_argument("--threshold", type=float, default=0.52)
    args = parser.parse_args()
    res = run_benchmark(args.dataset_path, args.model_path, args.threshold)
    print(json.dumps(res, indent=2))
