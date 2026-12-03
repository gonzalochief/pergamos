"""Evaluate indexed RAG retrieval against a local JSON query corpus."""

from __future__ import annotations

import argparse
import json
import sys

from pergamos.rag.benchmark import compare_strategies
from pergamos.rag.evaluation import load_evaluation_corpus, validate_metrics
from pergamos.rag.ranking import reciprocal_rank_fusion, tune_fusion_weights
from pergamos.rag.indexer import BookRAGIndex


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("corpus", help="Path to a JSON retrieval corpus")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--rag-dir", default=".pergamos_index")
    parser.add_argument("--minimum-recall", type=float, default=0.0)
    parser.add_argument("--minimum-mrr", type=float, default=0.0)
    args = parser.parse_args()

    index = BookRAGIndex(persist_dir=args.rag_dir)

    def vector_search(query: str, k: int) -> list[str]:
        response = index.search(query=query, k=k)
        nested_ids = response.get("ids", [])
        return [str(chunk_id) for group in nested_ids for chunk_id in group]

    def metadata_search(query: str, k: int) -> list[str]:
        response = index.search(query=query, k=k)
        metadatas = response.get("metadatas", [])
        ids = response.get("ids", [])
        chunks = []
        for outer_index, metadata_group in enumerate(metadatas):
            for inner_index, metadata in enumerate(metadata_group):
                if not isinstance(metadata, dict):
                    continue
                chunk_id = ids[outer_index][inner_index] if outer_index < len(ids) and inner_index < len(ids[outer_index]) else None
                chunks.append(str(chunk_id) if chunk_id else str(metadata.get("book_id", "")))
        return chunks[:k]

    def hybrid_search(query: str, k: int) -> list[str]:
        response = index.search(query=query, k=k)
        nested_ids = response.get("ids", [])
        vector_items = []
        for outer_index, ids in enumerate(nested_ids):
            for inner_index, chunk_id in enumerate(ids):
                vector_items.append({"id": str(chunk_id), "rank": inner_index + 1})

        metadata_items = []
        for chunk_id in metadata_search(query, k):
            metadata_items.append({"book_id": chunk_id, "rank": len(metadata_items) + 1})

        fused = reciprocal_rank_fusion([metadata_items, vector_items])
        return [str(item.get("id") or item.get("book_id") or "") for item in fused[:k]]

    corpus = load_evaluation_corpus(args.corpus)
    result = compare_strategies(
        corpus,
        {"vector": vector_search, "metadata": metadata_search, "hybrid": hybrid_search},
        k=args.k,
    )
    validated = {
        name: validate_metrics(metrics, args.minimum_recall, args.minimum_mrr)
        for name, metrics in result.items()
    }
    tuning = tune_fusion_weights(
        corpus,
        metadata_search=metadata_search,
        vector_search=vector_search,
        candidates=[(0.25, 1.0), (0.5, 1.0), (1.0, 1.0), (1.0, 0.5), (1.0, 0.25)],
        k=args.k,
    )
    output = {"strategies": validated, "tuned_fusion": tuning[0] if tuning else None}
    print(json.dumps(output, ensure_ascii=False, indent=2))

    if args.minimum_recall > 0.0 or args.minimum_mrr > 0.0:
        if not all(metrics["passed"] for metrics in validated.values()):
            sys.exit(1)


if __name__ == "__main__":
    main()
