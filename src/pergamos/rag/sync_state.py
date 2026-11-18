"""Persistent progress state for Calibre-to-RAG library synchronization."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path


STATE_FILE = "sync-state.json"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SyncStateStore:
    def __init__(self, persist_dir: str) -> None:
        self.persist_dir = Path(persist_dir)
        self.state_path = self.persist_dir / STATE_FILE

    def load(self) -> dict:
        if not self.state_path.exists():
            return {
                "version": 1,
                "status": "idle",
                "batch_size": 100,
                "force_refresh": False,
                "next_offset": 0,
                "pages": 0,
                "counts": {"indexed": 0, "skipped": 0, "unsupported": 0, "failed": 0, "removed": 0},
                "updated_at": None,
            }
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {"version": 1, "status": "idle"}
        except (OSError, json.JSONDecodeError):
            return {"version": 1, "status": "idle", "next_offset": 0}

    def save(self, state: dict) -> dict:
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        state = {**state, "version": 1, "updated_at": utc_now()}
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.state_path)
        return state
