"""Bridge to ml/score.py so the backend can call score_claim()."""
from __future__ import annotations

import sys

from app.config import ROOT_DIR

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from ml.score import model_available, model_metrics, score_claim, warm_up  # noqa: E402

__all__ = ["score_claim", "model_available", "model_metrics", "warm_up"]
