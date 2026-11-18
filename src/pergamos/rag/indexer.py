"""Index Calibre book content into a local vector store."""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from urllib.request import urlopen

from .extractors import extract_epub_sections, extract_pdf_pages, extract_text_from_epub, extract_text_from_pdf, split_text


def make_source_fingerprint(format_name: str, download_url: str, length: str | int | None = None) -> str:
    payload = json.dumps(
        {"format": format_name.lower(), "url": download_url, "length": str(length) if length is not None else None},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class BookRAGIndex:
    """Minimal RAG indexer for a Calibre book library.

    The metadata server remains the discovery layer. This class is intentionally focused on
    full-text indexing for selected book IDs and format URLs.
    """

    def __init__(self, persist_dir: str = ".pergamos_index", model_name: str = "all-MiniLM-L6-v2"):
        self.persist_dir = persist_dir
        self.model_name = model_name
        self.collection = None
        self._embedder = None

    def _ensure_dependencies(self) -> None:
        try:
            import chromadb
            from sentence_transformers import SentenceTransformer
        except ModuleNotFoundError as exc:  # pragma: no cover - exercised only when optional deps are missing
            raise RuntimeError("Install pergamos[rag] before using BookRAGIndex") from exc

        self._embedder = SentenceTransformer(self.model_name)
        client = chromadb.PersistentClient(path=self.persist_dir)
        self.collection = client.get_or_create_collection(
            name="pergamos_books",
            metadata={"hnsw:space": "cosine"},
        )

    def download_book(self, url: str, destination: str | Path) -> Path:
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(url) as response:
            target.write_bytes(response.read())
        return target

    def index_book(self, book_id: str, title: str, download_url: str, format_name: str, source_fingerprint: str | None = None) -> list[str]:
        """Download a book, extract text, split it into chunks, and store embeddings."""
        normalized = format_name.lower()
        if normalized not in {"epub", "pdf"}:
            raise ValueError(f"Unsupported book format for indexing: {format_name}")
        if self.collection is None or self._embedder is None:
            self._ensure_dependencies()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir) / f"{book_id}.{normalized}"
            self.download_book(download_url, tmp_path)

            if normalized == "epub":
                try:
                    sections = extract_epub_sections(str(tmp_path))
                except (FileNotFoundError, OSError):
                    sections = []
                    text = extract_text_from_epub(str(tmp_path))
                text = "\n".join(section["text"] for section in sections) if sections else text
            else:
                sections = []
                try:
                    pdf_pages = extract_pdf_pages(str(tmp_path))
                except (FileNotFoundError, OSError):
                    pdf_pages = []
                text = "\n".join(str(page["text"]) for page in pdf_pages) if pdf_pages else extract_text_from_pdf(str(tmp_path))

        chunk_records: list[tuple[str, str | None, int | None]] = []
        for section in sections:
            for chunk in split_text(section["text"], chunk_size=700, overlap=80):
                chunk_records.append((chunk, section["title"] or None, None))
        if normalized == "pdf" and "pdf_pages" in locals():
            for page in pdf_pages:
                for chunk in split_text(str(page["text"]), chunk_size=700, overlap=80):
                    chunk_records.append((chunk, None, int(page["page"])))
        elif not sections:
            chunk_records = [(chunk, None, None) for chunk in split_text(text, chunk_size=700, overlap=80)]

        chunks = [chunk for chunk, _, _ in chunk_records]
        ids = [f"{book_id}:{index}" for index in range(len(chunks))]
        fingerprint = source_fingerprint or make_source_fingerprint(format_name, download_url)
        metadatas = [
            {
                "book_id": str(book_id),
                "title": title,
                "format": format_name,
                "chunk_index": index,
                "section": chunk_records[index][1],
                "page_number": chunk_records[index][2],
                "source_fingerprint": fingerprint,
            }
            for index in range(len(chunks))
        ]
        existing_ids = set(self.collection.get(where={"book_id": str(book_id)}).get("ids", []))

        if chunks:
            embeddings = self._embedder.encode(chunks).tolist()
            self.collection.upsert(
                ids=ids,
                documents=chunks,
                embeddings=embeddings,
                metadatas=metadatas,
            )

        stale_ids = existing_ids.difference(ids)
        if stale_ids:
            self.collection.delete(ids=list(stale_ids))
        return chunks

    def list_books(self) -> list[dict[str, object]]:
        if self.collection is None or self._embedder is None:
            self._ensure_dependencies()

        records = self.collection.get(include=["metadatas"])
        books: dict[str, dict[str, object]] = {}
        for metadata in records.get("metadatas", []):
            if not isinstance(metadata, dict):
                continue
            book_id = str(metadata.get("book_id", "")).strip()
            if not book_id:
                continue
            entry = books.setdefault(
                book_id,
                {
                    "book_id": book_id,
                    "title": str(metadata.get("title") or "Unknown title"),
                    "formats": set(),
                    "chunk_count": 0,
                    "source_fingerprint": None,
                },
            )
            entry["chunk_count"] = int(entry["chunk_count"]) + 1
            format_name = metadata.get("format")
            if format_name:
                entry["formats"].add(str(format_name))
            if metadata.get("source_fingerprint"):
                entry["source_fingerprint"] = str(metadata["source_fingerprint"])

        result = []
        for book_id, entry in books.items():
            result.append(
                {
                    "book_id": book_id,
                    "title": entry["title"],
                    "formats": sorted(entry["formats"]),
                    "chunk_count": int(entry["chunk_count"]),
                    "source_fingerprint": entry["source_fingerprint"],
                }
            )
        return sorted(result, key=lambda item: (str(item["title"]).lower(), str(item["book_id"])))

    def delete_book(self, book_id: str) -> int:
        if self.collection is None or self._embedder is None:
            self._ensure_dependencies()

        normalized_book_id = str(book_id).strip()
        if not normalized_book_id:
            return 0

        existing_ids = set(self.collection.get(where={"book_id": normalized_book_id}).get("ids", []))
        if existing_ids:
            self.collection.delete(ids=list(existing_ids))
        return len(existing_ids)

    def refresh_book(self, book_id: str, title: str, download_url: str, format_name: str, source_fingerprint: str | None = None) -> list[str]:
        self.delete_book(book_id)
        return self.index_book(book_id, title, download_url, format_name, source_fingerprint)

    def search(self, query: str, book_ids: list[str] | None = None, k: int = 5):
        if self.collection is None or self._embedder is None:
            self._ensure_dependencies()

        where = {"book_id": {"$in": book_ids}} if book_ids else None
        return self.collection.query(
            query_texts=[query],
            n_results=k,
            where=where,
        )
