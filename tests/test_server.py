import asyncio
import json

from pergamos.rag.indexer import make_source_fingerprint
from pergamos.server import mcp


def test_server_registers_expected_tools():
    tools = asyncio.run(mcp.list_tools())
    assert {tool.name for tool in tools} == {
        "list_libraries",
        "search_books",
        "get_book_details",
        "list_all_books",
        "index_library",
        "sync_library",
        "sync_status",
        "sync_resume",
        "index_book_content",
        "search_book_content",
        "rag_search_library",
        "list_indexed_books",
        "delete_book_index",
        "refresh_book_index",
    }


def test_rag_search_library_combines_metadata_and_content(monkeypatch):
    class DummyBook:
        identifier = "42"
        title = "Distributed Systems"
        authors = ["Alice"]
        summary = "Summary"
        publisher = None
        published = None
        language = None
        tags = ["distributed"]
        formats = [{"format": "epub", "url": "https://example.test/book.epub"}]
        links = []

        def as_dict(self):
            return {
                "id": self.identifier,
                "title": self.title,
                "authors": self.authors,
                "summary": self.summary,
                "publisher": self.publisher,
                "published": self.published,
                "language": self.language,
                "tags": self.tags,
                "formats": self.formats,
                "links": self.links,
            }

    monkeypatch.setattr("pergamos.server._client", lambda: type("Client", (), {"search": lambda self, query, limit, offset: [DummyBook()]})())
    monkeypatch.setattr(
        "pergamos.server._rag_index",
        lambda: type("Index", (), {"search": lambda self, query, book_ids=None, k=5: {"ids": [["42:0"]], "documents": [["consensus is important"]], "metadatas": [[{"book_id": "42", "title": "Distributed Systems", "chunk_index": 0}]]}})(),
    )

    result = asyncio.run(mcp.call_tool("rag_search_library", {"query": "consensus", "limit": 5, "k": 2}))
    payload = json.loads(result.content[0].text)

    assert payload["query"] == "consensus"
    assert payload["metadata"][0]["id"] == "42"
    assert payload["content"][0]["id"] == "42:0"
    assert payload["content"][0]["document"] == "consensus is important"
    assert payload["hybrid_count"] == 2
    assert all("hybrid_score" in item for item in payload["hybrid_matches"])


def test_index_management_tools(monkeypatch):
    class FakeIndex:
        def list_books(self):
            return [{"book_id": "42", "title": "Distributed Systems", "formats": ["epub"], "chunk_count": 3, "source_fingerprint": make_source_fingerprint("epub", "https://example.test/42.epub")}]

        def delete_book(self, book_id):
            assert book_id == "42"
            return 3

    monkeypatch.setattr("pergamos.server._rag_index", lambda: FakeIndex())

    indexed = asyncio.run(mcp.call_tool("list_indexed_books", {}))
    assert json.loads(indexed.content[0].text)["books"][0]["book_id"] == "42"

    deleted = asyncio.run(mcp.call_tool("delete_book_index", {"book_id": "42"}))
    assert json.loads(deleted.content[0].text)["deleted_chunks"] == 3


def test_list_all_books_returns_titles(monkeypatch):
    class DummyBook:
        identifier = "42"
        title = "Distributed Systems"
        authors = ["Alice"]
        summary = "Summary"
        publisher = None
        published = None
        language = None
        tags = ["distributed"]
        formats = [{"format": "epub", "url": "https://example.test/book.epub"}]
        links = []

        def as_dict(self):
            return {
                "id": self.identifier,
                "title": self.title,
                "authors": self.authors,
                "summary": self.summary,
                "publisher": self.publisher,
                "published": self.published,
                "language": self.language,
                "tags": self.tags,
                "formats": self.formats,
                "links": self.links,
            }

    monkeypatch.setattr("pergamos.server._client", lambda: type("Client", (), {"list_all_books": lambda self, limit=100, offset=0: [DummyBook()]})())

    result = asyncio.run(mcp.call_tool("list_all_books", {"limit": 10, "offset": 0}))
    payload = json.loads(result.content[0].text)

    assert payload["count"] == 1
    assert payload["books"][0]["title"] == "Distributed Systems"
    assert payload["books"][0]["id"] == "42"


def test_index_library_skips_indexed_books_and_reports_failures(monkeypatch):
    class DummyBook:
        def __init__(self, identifier, title, formats):
            self.identifier = identifier
            self.title = title
            self.formats = formats

        def as_dict(self):
            return {"id": self.identifier, "title": self.title, "formats": self.formats}

    class FakeClient:
        def list_all_books(self, limit, offset):
            assert limit == 100
            assert offset == 0
            return [
                DummyBook("42", "Already Indexed", [{"format": "epub", "url": "https://example.test/42.epub"}]),
                DummyBook("77", "Needs Indexing", [{"format": "pdf", "url": "https://example.test/77.pdf"}]),
                DummyBook("88", "Unsupported", [{"format": "mobi", "url": "https://example.test/88.mobi"}]),
            ]

    class FakeIndex:
        def list_books(self):
            return [{"book_id": "42", "title": "Already Indexed", "formats": ["epub"], "chunk_count": 3, "source_fingerprint": make_source_fingerprint("epub", "https://example.test/42.epub")}]

        def index_book(self, book_id, title, download_url, format_name, source_fingerprint=None):
            if book_id == "77":
                raise RuntimeError("download failed")
            return ["chunk"]

    monkeypatch.setattr("pergamos.server._client", lambda: FakeClient())
    monkeypatch.setattr("pergamos.server._rag_index", lambda: FakeIndex())

    result = asyncio.run(mcp.call_tool("index_library", {"limit": 100, "offset": 0, "force_refresh": False}))
    payload = json.loads(result.content[0].text)

    assert payload["counts"] == {"indexed": 0, "skipped": 1, "unsupported": 1, "failed": 1}
    assert payload["results"][0]["status"] == "skipped"
    assert payload["results"][1]["status"] == "failed"
    assert payload["results"][2]["status"] == "unsupported"


def test_sync_library_pages_library_and_removes_stale_index(monkeypatch, tmp_path):
    class DummyBook:
        def __init__(self, identifier, title):
            self.identifier = identifier
            self.title = title
            self.formats = [{"format": "epub", "url": f"https://example.test/{identifier}.epub"}]

    class FakeClient:
        def list_all_books(self, limit, offset):
            if offset == 0:
                return [DummyBook("42", "Indexed"), DummyBook("77", "New")]
            return []

    class FakeIndex:
        def __init__(self):
            self.deleted = []

        def list_books(self):
            return [
                {"book_id": "42", "title": "Indexed", "formats": ["epub"], "chunk_count": 3, "source_fingerprint": make_source_fingerprint("epub", "https://example.test/42.epub")},
                {"book_id": "99", "title": "Deleted", "formats": ["epub"], "chunk_count": 2, "source_fingerprint": make_source_fingerprint("epub", "https://example.test/99.epub")},
            ]

        def index_book(self, book_id, title, download_url, format_name, source_fingerprint=None):
            return ["chunk"]

        def delete_book(self, book_id):
            self.deleted.append(book_id)
            return 2

    fake_index = FakeIndex()
    monkeypatch.setenv("PERGAMOS_RAG_DIR", str(tmp_path))
    monkeypatch.setattr("pergamos.server._client", lambda: FakeClient())
    monkeypatch.setattr("pergamos.server._rag_index", lambda: fake_index)

    result = asyncio.run(mcp.call_tool("sync_library", {"batch_size": 100, "force_refresh": False}))
    payload = json.loads(result.content[0].text)

    assert payload["counts"] == {"indexed": 1, "skipped": 1, "unsupported": 0, "failed": 0, "removed": 1}
    assert payload["pages"] == 1
    assert fake_index.deleted == ["99"]

    status = asyncio.run(mcp.call_tool("sync_status", {}))
    status_payload = json.loads(status.content[0].text)
    assert status_payload["status"] == "completed"
    assert {outcome["book_id"] for outcome in status_payload["outcomes"]} == {"42", "77", "99"}


def test_sync_library_refreshes_changed_source(monkeypatch):
    class DummyBook:
        identifier = "42"
        title = "Changed"
        formats = [{"format": "epub", "url": "https://example.test/42.epub", "length": "200"}]

    class FakeClient:
        def list_all_books(self, limit, offset):
            return [DummyBook()] if offset == 0 else []

    class FakeIndex:
        def list_books(self):
            return [{
                "book_id": "42",
                "title": "Old",
                "formats": ["epub"],
                "chunk_count": 3,
                "source_fingerprint": make_source_fingerprint("epub", "https://example.test/42.epub", "100"),
            }]

        def refresh_book(self, book_id, title, download_url, format_name, source_fingerprint=None):
            assert source_fingerprint == make_source_fingerprint("epub", "https://example.test/42.epub", "200")
            return ["new chunk"]

        def delete_book(self, book_id):
            return 0

    monkeypatch.setattr("pergamos.server._client", lambda: FakeClient())
    monkeypatch.setattr("pergamos.server._rag_index", lambda: FakeIndex())

    result = asyncio.run(mcp.call_tool("sync_library", {"batch_size": 100, "force_refresh": False}))
    payload = json.loads(result.content[0].text)

    assert payload["counts"] == {"indexed": 1, "skipped": 0, "unsupported": 0, "failed": 0, "removed": 0}


def test_sync_resume_continues_after_interruption(monkeypatch, tmp_path):
    from pergamos.calibre_client import CalibreError

    monkeypatch.setenv("PERGAMOS_RAG_DIR", str(tmp_path))

    class DummyBook:
        def __init__(self, identifier):
            self.identifier = identifier
            self.title = f"Book {identifier}"
            self.formats = [{"format": "epub", "url": f"https://example.test/{identifier}.epub", "length": "100"}]

    class FakeClient:
        def list_all_books(self, limit, offset):
            if offset == 0:
                return [DummyBook("42")]
            if offset == 1:
                raise CalibreError("temporary outage")
            if offset == 2:
                return []
            return [DummyBook("77")]

    class FakeIndex:
        def list_books(self):
            return []

        def index_book(self, book_id, title, download_url, format_name, source_fingerprint=None):
            return ["chunk"]

        def delete_book(self, book_id):
            return 0

    monkeypatch.setattr("pergamos.server._client", lambda: FakeClient())
    monkeypatch.setattr("pergamos.server._rag_index", lambda: FakeIndex())

    interrupted = asyncio.run(mcp.call_tool("sync_library", {"batch_size": 1, "force_refresh": False}))
    interrupted_payload = json.loads(interrupted.content[0].text)
    assert interrupted_payload["status"] == "interrupted"

    status = asyncio.run(mcp.call_tool("sync_status", {}))
    status_payload = json.loads(status.content[0].text)
    assert status_payload["status"] == "interrupted"
    assert status_payload["next_offset"] == 1

    class ResumedClient:
        def list_all_books(self, limit, offset):
            if offset == 1:
                return [DummyBook("77")]
            return []

    monkeypatch.setattr("pergamos.server._client", lambda: ResumedClient())

    resumed = asyncio.run(mcp.call_tool("sync_resume", {}))
    resumed_payload = json.loads(resumed.content[0].text)

    assert resumed_payload["status"] == "completed"
    assert resumed_payload["counts"]["indexed"] == 2


def test_sync_status_and_resume_tools(monkeypatch, tmp_path):
    monkeypatch.setenv("PERGAMOS_RAG_DIR", str(tmp_path))

    status = asyncio.run(mcp.call_tool("sync_status", {}))
    payload = json.loads(status.content[0].text)

    assert payload["status"] == "idle"

    resume = asyncio.run(mcp.call_tool("sync_resume", {"batch_size": 100, "force_refresh": False}))
    resume_payload = json.loads(resume.content[0].text)

    assert resume_payload["status"] in {"idle", "completed", "interrupted", "running"}


def test_search_book_content_includes_citation_metadata(monkeypatch):
    monkeypatch.setattr(
        "pergamos.server._rag_index",
        lambda: type(
            "Index",
            (),
            {"search": lambda self, query, book_ids=None, k=5: {"ids": [["42:0"]], "documents": [["consensus is important"]], "metadatas": [[{"book_id": "42", "title": "Distributed Systems", "format": "epub", "chunk_index": 0, "section": "Agreement", "page_number": None}]]}},
        )(),
    )

    result = asyncio.run(mcp.call_tool("search_book_content", {"query": "consensus", "book_ids": ["42"], "k": 2}))
    payload = json.loads(result.content[0].text)

    assert payload["matches"][0]["metadata"]["title"] == "Distributed Systems"
    assert payload["matches"][0]["metadata"]["section"] == "Agreement"
    assert payload["matches"][0]["metadata"]["source"] == "Distributed Systems (epub, section Agreement)"


def test_refresh_book_index_tool(monkeypatch):
    class FakeIndex:
        def refresh_book(self, *args, **kwargs):
            return ["refreshed"]

    monkeypatch.setattr("pergamos.server._rag_index", lambda: FakeIndex())

    refreshed = asyncio.run(mcp.call_tool("refresh_book_index", {"book_id": "42", "title": "Book", "download_url": "https://example.test/book.epub", "format_name": "epub"}))
    payload = json.loads(refreshed.content[0].text)

    assert payload["indexed"] is True
    assert payload["chunks"] == 1