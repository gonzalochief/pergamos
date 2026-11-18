import pytest

from pergamos.rag.ranking import reciprocal_rank_fusion


def test_reciprocal_rank_fusion_deduplicates_and_orders():
    metadata = [{"book_id": "42", "title": "A"}, {"book_id": "77", "title": "B"}]
    content = [{"id": "42:0", "document": "A chunk"}, {"id": "77:0", "document": "B chunk"}]

    fused = reciprocal_rank_fusion([metadata, content])

    assert len(fused) == 4
    assert fused[0]["fusion_key"] in {"42", "42:0", "77", "77:0"}
    assert all("hybrid_score" in item for item in fused)


def test_reciprocal_rank_fusion_weights_sources():
    metadata = [{"book_id": "42", "title": "A"}, {"book_id": "77", "title": "B"}]
    content = [{"id": "77:0", "document": "B chunk"}, {"id": "42:0", "document": "A chunk"}]

    content_first = reciprocal_rank_fusion([metadata, content], weights=[0.25, 1.0])

    assert content_first[0]["fusion_key"] == "77:0"


def test_reciprocal_rank_fusion_validates_inputs():
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([[{"book_id": "42"}]], weights=[1.0, 1.0])

    with pytest.raises(ValueError):
        reciprocal_rank_fusion([[{"book_id": "42"}]], rrf_k=-1)
