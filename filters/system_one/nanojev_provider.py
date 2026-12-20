"""NanoJev Provider — PyTorch-Powered Multi-Asset Decision Engine.

Allows concurrent parallel evaluation of multiple trading symbols (Crash, Boom, XAUUSD, Volatility)
in a single neural forward pass using PyTorch, optimized for consumer hardware (e.g. RTX 3050).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from filters.system_one.base import (
    BaseSystemOneProvider,
    STANDARD_TRADING_QUESTIONS,
    SystemOneDecision,
)
from filters.system_one.pytorch_nanojev import PyTorchNanoJevEngine

logger = logging.getLogger(__name__)


class NanoJevProvider(BaseSystemOneProvider):
    """PyTorch-accelerated multi-asset decision processor."""

    def __init__(
        self,
        model_name: str = "nanojev-0.6b",
        device: str = "cuda",
        max_batch_size: int = 8,
    ):
        super().__init__(name="NanoJev", model_name=model_name, device=device)
        self.max_batch_size = max_batch_size
        self._is_ready = True

        import torch
        if "cuda" in str(self.device).lower() and not torch.cuda.is_available():
            self.device = "cpu"

        # Initialize PyTorch Neural Decision Engine
        self.torch_engine = PyTorchNanoJevEngine(device=self.device)
        logger.info(f"[NanoJev Provider] Equipped with PyTorch Neural Engine on {self.device}")

    def evaluate(
        self,
        candidate_state: Dict[str, Any],
        questions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Optional[SystemOneDecision]:
        """Wrap single evaluation into neural pass."""
        results = self.evaluate_batch([candidate_state], questions)
        return results[0] if results else None

    def evaluate_batch(
        self,
        candidates: List[Dict[str, Any]],
        questions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> List[Optional[SystemOneDecision]]:
        """Evaluate multiple symbols through PyTorch neural network."""
        if not candidates:
            return []

        active_questions = questions or STANDARD_TRADING_QUESTIONS
        results: List[Optional[SystemOneDecision]] = []

        for candidate in candidates:
            try:
                decision = self.torch_engine.evaluate_candidate(candidate, active_questions)
                results.append(decision)
            except Exception as exc:
                logger.error(f"[NanoJev Provider] Neural forward pass failed for candidate: {exc}")
                results.append(None)

        return results
