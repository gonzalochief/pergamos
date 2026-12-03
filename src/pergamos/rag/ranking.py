"""Hybrid ranking utilities for metadata and vector retrieval results."""

from __future__ import annotations

from typing import Callable, Iterable

from .evaluation import evaluate_corpus


def reciprocal_rank_fusion(
    rankings: list[list[dict]],
    weights: list[float] | None = None,
    rrf_k: int = 60,
) -> list[dict]:
    """Fuse ranked result lists and attach the computed hybrid score."""
    if rrf_k < 0:
        raise ValueError("rrf_k must be non-negative")

    result_weights = weights or [1.0] * len(rankings)
    if len(result_weights) != len(rankings):
        raise ValueError("weights and rankings must have the same length")

    fused: dict[str, dict] = {}
    scores: dict[str, float] = {}

    for ranking_index, ranking in enumerate(rankings):
        weight = result_weights[ranking_index]
        for position, item in enumerate(ranking, start=1):
            key = str(item.get("id") or item.get("book_id") or "")
            if not key:
                continue
            if key not in fused:
                fused[key] = dict(item)
            scores[key] = scores.get(key, 0.0) + weight / (rrf_k + position)

    ordered = sorted(fused, key=lambda key: (-scores[key], key))
    output = []
    for key in ordered:
        item = dict(fused[key])
        item["hybrid_score"] = scores[key]
        item["fusion_key"] = key
        output.append(item)
    return output


def tune_fusion_weights(
    corpus: Iterable[dict],
    metadata_search: Callable[[str, int], list[str]],
    vector_search: Callable[[str, int], list[str]],
    candidates: Iterable[tuple[float, float]],
    k: int = 5,
) -> list[dict]:
    """Find the fusion weight pair with the best Recall@k, then MRR."""
    if k <= 0:
        raise ValueError("k must be positive")

    scored = []
    for metadata_weight, vector_weight in candidates:
        if metadata_weight < 0 or vector_weight < 0:
            raise ValueError("fusion weights must be non-negative")

        def hybrid_search(query: str, result_k: int) -> list[str]:
            metadata = [{"book_id": chunk_id} for chunk_id in metadata_search(query, result_k)]
            vector = [{"id": chunk_id} for chunk_id in vector_search(query, result_k)]
            return [
                str(item.get("id") or item.get("book_id") or "")
                for item in reciprocal_rank_fusion(
                    [metadata, vector],
                    weights=[metadata_weight, vector_weight],
                )[:result_k]
            ]

        metrics = evaluate_corpus(corpus, hybrid_search, k=k)
        scored.append({
            "metadata_weight": metadata_weight,
            "vector_weight": vector_weight,
            "metrics": metrics,
        })

    return sorted(scored, key=lambda item: (
        -item["metrics"]["recall_at_k"],
        -item["metrics"]["mrr"],
        item["metadata_weight"],
        item["vector_weight"],
    ))
