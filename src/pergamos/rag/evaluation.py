"""Small local retrieval evaluation helpers for RAG quality measurements."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Iterable


def load_evaluation_corpus(path: str | Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Evaluation corpus must be a JSON array")
    return data


def recall_at_k(relevant_ids: Iterable[str], ranked_ids: Iterable[str], k: int) -> float:
    relevant = set(str(item) for item in relevant_ids)
    if not relevant:
        return 0.0
    ranked = [str(item) for item in ranked_ids[:k]]
    return len(relevant.intersection(ranked)) / len(relevant)


def reciprocal_rank(relevant_ids: Iterable[str], ranked_ids: Iterable[str]) -> float:
    relevant = set(str(item) for item in relevant_ids)
    for position, chunk_id in enumerate(ranked_ids, start=1):
        if str(chunk_id) in relevant:
            return 1.0 / position
    return 0.0


def validate_metrics(metrics: dict, minimum_recall: float = 0.0, minimum_mrr: float = 0.0) -> dict:
    """Validate retrieval metrics against minimum quality thresholds."""
    if not 0.0 <= minimum_recall <= 1.0:
        raise ValueError("minimum_recall must be between 0 and 1")
    if not 0.0 <= minimum_mrr <= 1.0:
        raise ValueError("minimum_mrr must be between 0 and 1")

    recall_passed = float(metrics.get("recall_at_k", 0.0)) >= minimum_recall
    mrr_passed = float(metrics.get("mrr", 0.0)) >= minimum_mrr
    return {
        **metrics,
        "minimum_recall": minimum_recall,
        "minimum_mrr": minimum_mrr,
        "passed": recall_passed and mrr_passed,
    }


def evaluate_corpus(
    corpus: Iterable[dict],
    search: Callable[[str, int], list[str]],
    k: int = 5,
) -> dict:
    queries = list(corpus)
    recalls: list[float] = []
    reciprocal_ranks: list[float] = []

    for case in queries:
        query = str(case["query"])
        relevant = [str(item) for item in case.get("relevant_ids", [])]
        ranked = [str(item) for item in search(query, k)]
        recalls.append(recall_at_k(relevant, ranked, k))
        reciprocal_ranks.append(reciprocal_rank(relevant, ranked))

    count = len(queries)
    return {
        "queries": count,
        "k": k,
        "recall_at_k": sum(recalls) / count if count else 0.0,
        "mrr": sum(reciprocal_ranks) / count if count else 0.0,
    }
