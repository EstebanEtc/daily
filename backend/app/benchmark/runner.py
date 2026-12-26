"""Compatibility shim: the prototype evaluator (phase 2b) moved to ``app.ai.evaluator`` (production code)."""
from app.ai.evaluator import EvalRecord, evaluate_article

__all__ = ["EvalRecord", "evaluate_article"]
