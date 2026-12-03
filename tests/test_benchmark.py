from pergamos.rag.benchmark import compare_strategies


def test_compare_strategies_reports_each_metric():
    corpus = [{"query": "consensus", "relevant_ids": ["42:0"]}]

    strategies = {
        "vector": lambda query, k: ["42:0", "42:1"][:k],
        "metadata": lambda query, k: ["42:1", "42:0"][:k],
        "hybrid": lambda query, k: ["42:0", "42:1"][:k],
    }

    result = compare_strategies(corpus, strategies, k=2)

    assert set(result) == {"vector", "metadata", "hybrid"}
    assert result["vector"] == {"queries": 1, "k": 2, "recall_at_k": 1.0, "mrr": 1.0}
    assert result["metadata"] == {"queries": 1, "k": 2, "recall_at_k": 1.0, "mrr": 0.5}
    assert result["hybrid"] == {"queries": 1, "k": 2, "recall_at_k": 1.0, "mrr": 1.0}
