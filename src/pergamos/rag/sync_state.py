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

    def _default_state(self) -> dict:
        return {
            "version": 1,
            "status": "idle",
            "batch_size": 100,
            "force_refresh": False,
            "next_offset": 0,
            "pages": 0,
            "counts": {"indexed": 0, "skipped": 0, "unsupported": 0, "failed": 0, "removed": 0},
            "seen_ids": [],
            "updated_at": None,
        }

    def _safe_positive_int(self, value, default: int, maximum: int | None = None) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            return default
        if value < 0:
            return default
        if maximum is not None and value > maximum:
            return default
        return value

    def normalize(self, data: dict | None, warning: str | None = None) -> dict:
        state = self._default_state()
        if not isinstance(data, dict):
            data = {}

        status = data.get("status")
        if status not in {"idle", "running", "interrupted", "completed"}:
            status = "idle"
        state["status"] = status

        state["batch_size"] = self._safe_positive_int(data.get("batch_size"), 100, 1000)
        state["next_offset"] = self._safe_positive_int(data.get("next_offset"), 0)
        state["pages"] = self._safe_positive_int(data.get("pages"), 0)
        state["force_refresh"] = data.get("force_refresh") if isinstance(data.get("force_refresh"), bool) else False

        source_counts = data.get("counts")
        if not isinstance(source_counts, dict):
            source_counts = {}
        normalized_counts = {}
        for key in ("indexed", "skipped", "unsupported", "failed", "removed"):
            normalized_counts[key] = self._safe_positive_int(source_counts.get(key), 0)
        state["counts"] = normalized_counts

        seen_ids = data.get("seen_ids")
        if isinstance(seen_ids, list):
            state["seen_ids"] = sorted({str(item).strip() for item in seen_ids if item is not None and str(item).strip()})

        for key in ("started_at", "completed_at", "updated_at", "last_error"):
            value = data.get(key)
            if isinstance(value, str):
                state[key] = value
        if warning:
            state["warning"] = warning
        return state

    def load(self) -> dict:
        if not self.state_path.exists():
            return self.normalize(None)
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return self.normalize(None, "Stored sync state was not a JSON object")
            if data.get("version") not in {None, 1}:
                return self.normalize(data, "Unsupported sync state version; defaults applied")
            return self.normalize(data)
        except (OSError, json.JSONDecodeError):
            return self.normalize(None, "Stored sync state was malformed; defaults applied")

    def save(self, state: dict) -> dict:
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        state = self.normalize({**state, "version": 1, "updated_at": utc_now()})
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.state_path)
        return state
