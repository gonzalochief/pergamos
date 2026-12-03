"""MCP stdio server exposing read-only Calibre tools and optional book-content RAG tools."""

from __future__ import annotations

import datetime
import json
import os

from mcp.server.mcpserver import MCPServer

from .calibre_client import CalibreClient, CalibreError
from .config import ConfigurationError, Settings
from .rag.indexer import BookRAGIndex, make_source_fingerprint
from .rag.ranking import reciprocal_rank_fusion
from .rag.sync_state import SyncStateStore

mcp = MCPServer("Pergamos Calibre")


def _client() -> CalibreClient:
    return CalibreClient(Settings.from_environment())


@mcp.tool()
def list_libraries() -> str:
    """List the libraries exposed by the configured Calibre Content Server."""
    try:
        page = _client().list_libraries()
        return json.dumps({"libraries": [book.as_dict() for book in page.books]}, ensure_ascii=False)
    except (ConfigurationError, CalibreError) as error:
        return json.dumps({"error": str(error)})


@mcp.tool()
def search_books(query: str, limit: int = 20, offset: int = 0) -> str:
    """Search Calibre books by metadata and return book details plus available formats."""
    if not query.strip():
        return json.dumps({"error": "query must not be empty"})
    if not 1 <= limit <= 100 or offset < 0:
        return json.dumps({"error": "limit must be 1-100 and offset must be non-negative"})
    try:
        books = _client().search(query.strip(), limit, offset)
        return json.dumps({"query": query, "count": len(books), "books": [book.as_dict() for book in books]}, ensure_ascii=False)
    except (ConfigurationError, CalibreError) as error:
        return json.dumps({"error": str(error)})


@mcp.tool()
def get_book_details(identifier: str) -> str:
    """Return detailed metadata and available format links for one Calibre book."""
    if not identifier.strip():
        return json.dumps({"error": "identifier must not be empty"})
    try:
        return json.dumps(_client().get_book(identifier.strip()).as_dict(), ensure_ascii=False)
    except (ConfigurationError, CalibreError) as error:
        return json.dumps({"error": str(error)})


@mcp.tool()
def list_all_books(limit: int = 100, offset: int = 0) -> str:
    """List all books in the library by title, useful for later research and indexing work."""
    if not 1 <= limit <= 1000 or offset < 0:
        return json.dumps({"error": "limit must be 1-1000 and offset must be non-negative"})
    try:
        books = _client().list_all_books(limit=limit, offset=offset)
        return json.dumps({"count": len(books), "books": [book.as_dict() for book in books]}, ensure_ascii=False)
    except (ConfigurationError, CalibreError) as error:
        return json.dumps({"error": str(error)})


def _preferred_format(formats: list[dict[str, str]]) -> dict[str, str] | None:
    supported: dict[str, dict[str, str]] = {}
    for item in formats:
        format_name = str(item.get("format") or "").strip().lower()
        url = str(item.get("url") or "").strip()
        if not format_name:
            lowered = f"{item.get('title', '')} {item.get('type', '')} {url}".lower()
            if "epub" in lowered or "application/epub+zip" in lowered:
                format_name = "epub"
            elif "pdf" in lowered:
                format_name = "pdf"
        if format_name in {"epub", "pdf"} and url:
            length = item.get("length")
            supported.setdefault(format_name, {
                "format": format_name,
                "url": url,
                "length": str(length) if length is not None else None,
            })
    preferred = supported.get("epub") or supported.get("pdf")
    if preferred:
        preferred["source_fingerprint"] = make_source_fingerprint(
            preferred["format"], preferred["url"], preferred.get("length")
        )
    return preferred


def _process_library_books(index: BookRAGIndex, books: list, force_refresh: bool, indexed_fingerprints: dict[str, str | None]) -> tuple[dict[str, int], list[dict[str, object]]]:
    counts = {"indexed": 0, "skipped": 0, "unsupported": 0, "failed": 0}
    results: list[dict[str, object]] = []
    for book in books:
        book_id = str(book.identifier).strip()
        title = str(book.title).strip()
        formats = getattr(book, "formats", [])
        preferred = _preferred_format(formats)

        if not preferred:
            counts["unsupported"] += 1
            results.append({"book_id": book_id, "title": title, "status": "unsupported", "format": None})
            continue

        source_changed = (
            book_id in indexed_fingerprints
            and indexed_fingerprints[book_id] != preferred["source_fingerprint"]
        )
        if book_id in indexed_fingerprints and not force_refresh and not source_changed:
            counts["skipped"] += 1
            results.append({"book_id": book_id, "title": title, "status": "skipped", "format": preferred["format"]})
            continue
        try:
            if force_refresh or source_changed:
                chunks = index.refresh_book(book_id, title, preferred["url"], preferred["format"], preferred["source_fingerprint"])
            else:
                chunks = index.index_book(book_id, title, preferred["url"], preferred["format"], preferred["source_fingerprint"])
            counts["indexed"] += 1
            indexed_fingerprints[book_id] = preferred["source_fingerprint"]
            results.append({"book_id": book_id, "title": title, "status": "indexed", "format": preferred["format"], "chunks": len(chunks)})
        except Exception as error:
            counts["failed"] += 1
            results.append({"book_id": book_id, "title": title, "status": "failed", "format": preferred["format"], "error": str(error)})

    return counts, results


@mcp.tool()
def index_library(limit: int = 100, offset: int = 0, force_refresh: bool = False) -> str:
    """Incrementally index EPUB or PDF content for a page of Calibre library books."""
    if not 1 <= limit <= 1000 or offset < 0:
        return json.dumps({"error": "limit must be 1-1000 and offset must be non-negative"})
    try:
        books = _client().list_all_books(limit=limit, offset=offset)
        index = _rag_index()
        indexed_fingerprints = {
            str(item.get("book_id", "")).strip(): item.get("source_fingerprint")
            for item in index.list_books()
            if str(item.get("book_id", "")).strip()
        }
        counts, results = _process_library_books(index, books, force_refresh, indexed_fingerprints)
    except (ConfigurationError, CalibreError) as error:
        return json.dumps({"error": str(error)})
    except Exception as error:
        return json.dumps({"error": str(error)})

    return json.dumps(
        {
            "offset": offset,
            "limit": limit,
            "count": len(books),
            "counts": counts,
            "results": results,
        },
        ensure_ascii=False,
    )


def _sync_store() -> SyncStateStore:
    return SyncStateStore(os.environ.get("PERGAMOS_RAG_DIR", ".pergamos_index"))


def _run_sync(batch_size: int, force_refresh: bool, resume_offset: int = 0, initial_state: dict | None = None) -> str:
    store = _sync_store()
    counts = (initial_state or {}).get("counts", {}).copy() or {"indexed": 0, "skipped": 0, "unsupported": 0, "failed": 0, "removed": 0}
    for key in ("indexed", "skipped", "unsupported", "failed", "removed"):
        counts.setdefault(key, 0)
    pages = int((initial_state or {}).get("pages", 0))
    results: list[dict[str, object]] = list((initial_state or {}).get("outcomes", []))

    state = store.save({
        "status": "running",
        "batch_size": batch_size,
        "force_refresh": force_refresh,
        "next_offset": resume_offset,
        "pages": pages,
        "counts": counts,
        "seen_ids": sorted((initial_state or {}).get("seen_ids", [])),
        "outcomes": results,
        "started_at": (initial_state or {}).get("started_at") or datetime.datetime.now(datetime.timezone.utc).isoformat(),
    })

    try:
        client = _client()
        index = _rag_index()
        indexed_entries = index.list_books()
        indexed_fingerprints = {
            str(item.get("book_id", "")).strip(): item.get("source_fingerprint")
            for item in indexed_entries
            if str(item.get("book_id", "")).strip()
        }
    except (ConfigurationError, CalibreError) as error:
        state = store.save({**state, "status": "interrupted", "last_error": str(error), "next_offset": resume_offset})
        return json.dumps({"status": "interrupted", "error": str(error), "pages": pages, "counts": counts, "results": results, "next_offset": resume_offset}, ensure_ascii=False)
    except Exception as error:
        state = store.save({**state, "status": "interrupted", "last_error": str(error), "next_offset": resume_offset})
        return json.dumps({"status": "interrupted", "error": str(error), "pages": pages, "counts": counts, "results": results, "next_offset": resume_offset}, ensure_ascii=False)

    present_ids = set((initial_state or {}).get("seen_ids", []))
    offset = resume_offset

    while True:
        try:
            books = client.list_all_books(limit=batch_size, offset=offset)
        except (ConfigurationError, CalibreError) as error:
            state = store.save({**state, "status": "interrupted", "last_error": str(error), "next_offset": offset, "pages": pages, "counts": counts})
            return json.dumps({"status": "interrupted", "error": str(error), "pages": pages, "counts": counts, "results": results, "next_offset": offset}, ensure_ascii=False)

        if not books:
            break
        pages += 1
        for book in books:
            book_id = str(book.identifier).strip()
            if book_id:
                present_ids.add(book_id)

        page_counts, page_results = _process_library_books(index, books, force_refresh, indexed_fingerprints)
        for key in ("indexed", "skipped", "unsupported", "failed"):
            counts[key] += page_counts[key]
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        persisted_page_results = []
        for outcome in page_results:
            persisted_outcome = {**outcome, "timestamp": timestamp}
            persisted_page_results.append(persisted_outcome)
        results.extend(persisted_page_results)

        state = store.save({
            **state,
            "status": "running",
            "next_offset": offset + len(books),
            "pages": pages,
            "counts": counts,
            "seen_ids": sorted(present_ids),
            "outcomes": results,
        })

        if len(books) < batch_size:
            offset += len(books)
            break
        offset += batch_size

    stale_ids = set(indexed_fingerprints).difference(present_ids)
    removed_results: list[dict[str, object]] = []
    for stale_id in sorted(stale_ids):
        try:
            deleted = index.delete_book(stale_id)
            counts["removed"] += 1
            removed_results.append({"book_id": stale_id, "status": "removed", "deleted_chunks": deleted})
        except Exception as error:
            removed_results.append({"book_id": stale_id, "status": "failed", "error": str(error)})

    removed_timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    persisted_removed_results = [{**outcome, "timestamp": removed_timestamp} for outcome in removed_results]
    results.extend(persisted_removed_results)
    store.save({
        **state,
        "status": "completed",
        "next_offset": 0,
        "pages": pages,
        "counts": counts,
        "seen_ids": sorted(present_ids),
        "outcomes": results,
        "completed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "last_error": None,
    })
    return json.dumps(
        {
            "status": "completed",
            "batch_size": batch_size,
            "pages": pages,
            "count": len(present_ids),
            "counts": counts,
            "results": results,
        },
        ensure_ascii=False,
    )


@mcp.tool()
def sync_library(batch_size: int = 100, force_refresh: bool = False) -> str:
    """Automatically sync the complete Calibre library into the local RAG index."""
    if not 1 <= batch_size <= 1000:
        return json.dumps({"error": "batch_size must be 1-1000"})
    return _run_sync(batch_size=batch_size, force_refresh=force_refresh)


@mcp.tool()
def sync_status() -> str:
    """Return the persisted state of the last library synchronization."""
    return json.dumps(_sync_store().load(), ensure_ascii=False)


@mcp.tool()
def sync_resume(batch_size: int = 100, force_refresh: bool = False) -> str:
    """Resume an interrupted library synchronization from its saved offset."""
    if not 1 <= batch_size <= 1000:
        return json.dumps({"error": "batch_size must be 1-1000"})
    state = _sync_store().load()
    if state.get("status") not in {"interrupted", "running"}:
        return json.dumps({"status": state.get("status", "idle")}, ensure_ascii=False)
    saved_batch = int(state.get("batch_size", batch_size))
    saved_force = bool(state.get("force_refresh", force_refresh))
    return _run_sync(
        batch_size=saved_batch,
        force_refresh=saved_force,
        resume_offset=int(state.get("next_offset", 0)),
        initial_state=state,
    )


def _rag_index() -> BookRAGIndex:
    return BookRAGIndex(persist_dir=os.environ.get("PERGAMOS_RAG_DIR", ".pergamos_index"))


def _search_matches(response: dict) -> list[dict[str, object]]:
    ids = response.get("ids", [])
    documents = response.get("documents", [])
    metadatas = response.get("metadatas", [])
    matches: list[dict[str, object]] = []
    for index, doc_list in enumerate(documents):
        for doc_index, document in enumerate(doc_list):
            metadata = (metadatas[index][doc_index] if index < len(metadatas) and doc_index < len(metadatas[index]) else {})
            if not isinstance(metadata, dict):
                metadata = {}
            title = str(metadata.get("title") or "Unknown title")
            format_name = str(metadata.get("format") or "unknown")
            chunk_index = metadata.get("chunk_index")
            section = str(metadata.get("section") or "").strip()
            page_number = metadata.get("page_number")
            if page_number is not None:
                location = f"page {page_number}"
            elif section:
                location = f"section {section}"
            elif chunk_index is not None:
                location = f"chunk {chunk_index}"
            else:
                location = format_name
            source = f"{title} ({format_name}, {location})"
            metadata = {**metadata, "section": section or None, "page_number": page_number}
            metadata = {**metadata, "title": title, "format": format_name, "source": source}
            matches.append({
                "id": ids[index][doc_index] if index < len(ids) and doc_index < len(ids[index]) else None,
                "document": document,
                "metadata": metadata,
            })
    return matches


@mcp.tool()
def index_book_content(book_id: str, title: str, download_url: str, format_name: str) -> str:
    """Download a book file, extract text, split it into chunks, and index the content for semantic search."""
    if not book_id.strip():
        return json.dumps({"error": "book_id must not be empty"})
    if not title.strip():
        return json.dumps({"error": "title must not be empty"})
    if not download_url.strip():
        return json.dumps({"error": "download_url must not be empty"})
    if not format_name.strip():
        return json.dumps({"error": "format_name must not be empty"})
    try:
        chunks = _rag_index().index_book(book_id.strip(), title.strip(), download_url.strip(), format_name.strip())
        return json.dumps(
            {
                "book_id": book_id.strip(),
                "title": title.strip(),
                "format": format_name.strip(),
                "chunks": len(chunks),
                "indexed": True,
            },
            ensure_ascii=False,
        )
    except Exception as error:  # pragma: no cover - exercised at runtime if optional deps are missing
        return json.dumps({"error": str(error), "indexed": False}, ensure_ascii=False)


@mcp.tool()
def search_book_content(query: str, book_ids: list[str] | None = None, k: int = 5) -> str:
    """Search the indexed text for relevant chunks within one or more Calibre books."""
    if not query.strip():
        return json.dumps({"error": "query must not be empty"})
    if k <= 0:
        return json.dumps({"error": "k must be positive"})
    try:
        response = _rag_index().search(query.strip(), book_ids=book_ids, k=k)
        matches = _search_matches(response)
        return json.dumps({"query": query.strip(), "count": len(matches), "matches": matches}, ensure_ascii=False)
    except Exception as error:  # pragma: no cover - exercised at runtime if optional deps are missing
        return json.dumps({"error": str(error)}, ensure_ascii=False)


@mcp.tool()
def list_indexed_books() -> str:
    """List the books currently indexed in the local vector store, along with chunk counts."""
    try:
        books = _rag_index().list_books()
        return json.dumps({"count": len(books), "books": books}, ensure_ascii=False)
    except Exception as error:  # pragma: no cover - exercised when the optional index dependencies are missing
        return json.dumps({"error": str(error)}, ensure_ascii=False)


@mcp.tool()
def delete_book_index(book_id: str) -> str:
    """Remove all indexed chunks associated with a single Calibre book ID."""
    if not book_id.strip():
        return json.dumps({"error": "book_id must not be empty"})
    try:
        deleted = _rag_index().delete_book(book_id.strip())
        return json.dumps({"book_id": book_id.strip(), "deleted_chunks": deleted}, ensure_ascii=False)
    except Exception as error:  # pragma: no cover - exercised when the optional index dependencies are missing
        return json.dumps({"error": str(error), "deleted_chunks": 0}, ensure_ascii=False)


@mcp.tool()
def refresh_book_index(book_id: str, title: str, download_url: str, format_name: str) -> str:
    """Delete stale chunks for a book and reindex the current file so the local content store stays fresh."""
    if not book_id.strip():
        return json.dumps({"error": "book_id must not be empty"})
    if not title.strip():
        return json.dumps({"error": "title must not be empty"})
    if not download_url.strip():
        return json.dumps({"error": "download_url must not be empty"})
    if not format_name.strip():
        return json.dumps({"error": "format_name must not be empty"})
    try:
        chunks = _rag_index().refresh_book(book_id.strip(), title.strip(), download_url.strip(), format_name.strip())
        return json.dumps(
            {
                "book_id": book_id.strip(),
                "title": title.strip(),
                "format": format_name.strip(),
                "chunks": len(chunks),
                "indexed": True,
            },
            ensure_ascii=False,
        )
    except Exception as error:  # pragma: no cover - exercised at runtime if optional deps are missing
        return json.dumps({"error": str(error), "indexed": False}, ensure_ascii=False)


@mcp.tool()
def rag_search_library(query: str, limit: int = 10, offset: int = 0, k: int = 5) -> str:
    """Run a metadata search and, when available, a semantic search over the indexed content in a single call."""
    if not query.strip():
        return json.dumps({"error": "query must not be empty"})
    if not 1 <= limit <= 100 or offset < 0:
        return json.dumps({"error": "limit must be 1-100 and offset must be non-negative"})
    if k <= 0:
        return json.dumps({"error": "k must be positive"})
    try:
        books = _client().search(query.strip(), limit, offset)
    except (ConfigurationError, CalibreError) as error:
        return json.dumps({"error": str(error)})

    metadata = [book.as_dict() for book in books]
    content_matches: list[dict[str, object]] = []
    candidate_ids = [str(book.identifier).strip() for book in books if str(book.identifier).strip()]
    if candidate_ids:
        try:
            response = _rag_index().search(query.strip(), book_ids=candidate_ids, k=k)
            content_matches = _search_matches(response)
        except Exception:  # pragma: no cover - exercised at runtime if the optional index is absent
            content_matches = []

    hybrid_matches = reciprocal_rank_fusion([metadata, content_matches], weights=[0.75, 1.0])
    return json.dumps(
        {
            "query": query.strip(),
            "count": len(metadata),
            "metadata": metadata,
            "content_count": len(content_matches),
            "content": content_matches,
            "hybrid_count": len(hybrid_matches),
            "hybrid_matches": hybrid_matches,
        },
        ensure_ascii=False,
    )


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()