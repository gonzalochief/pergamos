from pergamos.rag.ranking import tune_fusion_weights


def test_tune_fusion_weights_selects_highest_recall_and_mrr():
    corpus = [{"query": "consensus", "relevant_ids": ["42:0"]}]

    tuned = tune_fusion_weights(
        corpus,
        metadata_search=lambda query, k: ["42:1", "42:0"],
        vector_search=lambda query, k: ["42:0", "42:1"],
        candidates=[(0.25, 1.0), (1.0, 1.0), (1.0, 0.25)],
        k=2,
    )

    assert tuned[0]["metadata_weight"] == 0.25
    assert tuned[0]["vector_weight"] == 1.0
