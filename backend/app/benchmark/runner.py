"""Compatibilité : l'évaluateur du prototype (phase 2b) est devenu ``app.ai.evaluator`` (code de production)."""
from app.ai.evaluator import EvalRecord, evaluate_article

__all__ = ["EvalRecord", "evaluate_article"]
