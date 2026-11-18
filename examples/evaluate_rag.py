"""Evaluate indexed RAG retrieval against a local JSON query corpus."""

from __future__ import annotations

import argparse
import json

from pergamos.rag.evaluation import evaluate_corpus, load_evaluation_corpus
from pergamos.rag.indexer import BookRAGIndex


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("corpus", help="Path to a JSON retrieval corpus")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--rag-dir", default=".pergamos_index")
    args = parser.parse_args()

    index = BookRAGIndex(persist_dir=args.rag_dir)

    def search(query: str, k: int) -> list[str]:
        response = index.search(query=query, k=k)
        nested_ids = response.get("ids", [])
        return [str(chunk_id) for group in nested_ids for chunk_id in group]

    result = evaluate_corpus(load_evaluation_corpus(args.corpus), search, k=args.k)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
