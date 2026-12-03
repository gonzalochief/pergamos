import json

from pergamos.rag.sync_state import SyncStateStore


def default_state(store):
    return store.load()


def test_sync_state_loads_default_when_missing(tmp_path):
    state = default_state(SyncStateStore(str(tmp_path)))

    assert state["status"] == "idle"
    assert state["next_offset"] == 0
    assert state["counts"] == {"indexed": 0, "skipped": 0, "unsupported": 0, "failed": 0, "removed": 0}


def test_sync_state_recovers_from_malformed_json(tmp_path):
    store = SyncStateStore(str(tmp_path))
    tmp_path.mkdir(parents=True, exist_ok=True)
    store.state_path.write_text("{broken", encoding="utf-8")

    state = store.load()

    assert state["status"] == "idle"
    assert state["next_offset"] == 0


def test_sync_state_normalizes_partial_and_invalid_fields(tmp_path):
    store = SyncStateStore(str(tmp_path))
    tmp_path.mkdir(parents=True, exist_ok=True)
    store.state_path.write_text(json.dumps({
        "status": "unknown",
        "next_offset": -5,
        "batch_size": "bad",
        "counts": {"indexed": "many", "skipped": 2},
        "seen_ids": [42, None, "77"],
    }), encoding="utf-8")

    state = store.load()

    assert state["status"] == "idle"
    assert state["next_offset"] == 0
    assert state["batch_size"] == 100
    assert state["counts"] == {"indexed": 0, "skipped": 2, "unsupported": 0, "failed": 0, "removed": 0}
    assert state["seen_ids"] == ["42", "77"]


def test_sync_state_normalizes_per_book_outcomes(tmp_path):
    store = SyncStateStore(str(tmp_path))
    state = store.normalize({
        "status": "completed",
        "outcomes": [
            {"book_id": "42", "title": "Indexed", "status": "indexed", "format": "epub", "chunks": 3, "timestamp": "2026-12-03T12:00:00Z"},
            {"book_id": "77", "title": "Failed", "status": "failed", "format": "pdf", "error": "download failed", "timestamp": "2026-12-03T12:01:00Z"},
            {"book_id": None, "status": "ignored"},
        ],
    })

    assert state["outcomes"] == [
        {"book_id": "42", "title": "Indexed", "status": "indexed", "format": "epub", "chunks": 3, "timestamp": "2026-12-03T12:00:00Z"},
        {"book_id": "77", "title": "Failed", "status": "failed", "format": "pdf", "chunks": None, "error": "download failed", "timestamp": "2026-12-03T12:01:00Z"},
    ]


def test_sync_state_save_and_reload(tmp_path):
    store = SyncStateStore(str(tmp_path))
    saved = store.save({"status": "interrupted", "next_offset": 100, "counts": {"indexed": 3}})

    reloaded = store.load()

    assert reloaded["status"] == "interrupted"
    assert reloaded["next_offset"] == 100
    assert reloaded["counts"]["indexed"] == 3
    assert reloaded["updated_at"] == saved["updated_at"]
