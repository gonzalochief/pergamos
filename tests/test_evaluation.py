import json

from pergamos.rag.evaluation import evaluate_corpus, load_evaluation_corpus, recall_at_k, reciprocal_rank, validate_metrics


def test_recall_at_k_and_reciprocal_rank():
    relevant = ["42:0", "42:2"]
    ranked = ["42:1", "42:0", "42:3", "42:2"]

    assert recall_at_k(relevant, ranked, k=2) == 0.5
    assert recall_at_k(relevant, ranked, k=4) == 1.0
    assert reciprocal_rank(relevant, ranked) == 0.5


def test_evaluate_corpus_with_search_callback():
    corpus = [
        {"query": "consensus", "relevant_ids": ["42:0"]},
        {"query": "fault tolerance", "relevant_ids": ["77:3"]},
    ]

    rankings = {
        "consensus": ["42:0", "42:1"],
        "fault tolerance": ["77:4", "77:3"],
    }

    result = evaluate_corpus(corpus, lambda query, k: rankings[query][:k], k=2)

    assert result == {"queries": 2, "k": 2, "recall_at_k": 1.0, "mrr": 0.75}


def test_validate_metrics_passes_and_fails_thresholds():
    metrics = {"queries": 2, "k": 5, "recall_at_k": 0.75, "mrr": 0.5}

    assert validate_metrics(metrics, minimum_recall=0.75, minimum_mrr=0.5)["passed"] is True
    assert validate_metrics(metrics, minimum_recall=0.8, minimum_mrr=0.5)["passed"] is False


def test_load_evaluation_corpus(tmp_path):
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps([{"query": "test", "relevant_ids": ["42:0"]}]), encoding="utf-8")

    assert load_evaluation_corpus(path) == [{"query": "test", "relevant_ids": ["42:0"]}]
