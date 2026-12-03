"""Run inside the Pergamos container to verify RAG dependencies and persistence."""

from __future__ import annotations

import json
import os
from pathlib import Path


def main() -> None:
    persist_dir = os.environ.get("PERGAMOS_RAG_DIR", "/tmp/pergamos_smoke")
    Path(persist_dir).mkdir(parents=True, exist_ok=True)

    import chromadb
    import ebooklib
    import pypdf
    import sentence_transformers

    import mcp
    from pergamos.server import mcp as pergamos_mcp

    client = chromadb.PersistentClient(path=persist_dir)
    collection = client.get_or_create_collection("pergamos_docker_smoke")
    collection.upsert(
        ids=["docker-smoke:0"],
        documents=["Docker RAG persistence smoke document"],
        embeddings=[[0.1, 0.2, 0.3]],
        metadatas=[{"book_id": "docker-smoke", "title": "Docker Smoke"}],
    )
    result = collection.get(ids=["docker-smoke:0"])
    persisted = bool(result.get("ids") and "docker-smoke:0" in result["ids"])

    print(json.dumps({
        "chromadb": True,
        "ebooklib": True,
        "pypdf": True,
        "sentence_transformers": True,
        "mcp": True,
        "pergamos_mcp": bool(pergamos_mcp),
        "persisted": persisted,
        "persist_dir": persist_dir,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
