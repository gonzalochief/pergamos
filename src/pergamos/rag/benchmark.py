"""Compare retrieval strategies with the local RAG evaluation metrics."""

from __future__ import annotations

from typing import Callable, Iterable

from .evaluation import evaluate_corpus


def compare_strategies(
    corpus: Iterable[dict],
    strategies: dict[str, Callable[[str, int], list[str]]],
    k: int = 5,
) -> dict[str, dict]:
    """Evaluate each named retrieval strategy against the same corpus."""
    return {
        name: evaluate_corpus(corpus, search, k=k)
        for name, search in strategies.items()
    }
