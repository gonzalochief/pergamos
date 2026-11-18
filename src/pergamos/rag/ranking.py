"""Hybrid ranking utilities for metadata and vector retrieval results."""

from __future__ import annotations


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
