"""Text extraction and chunking utilities for indexed books."""

from __future__ import annotations

from html.parser import HTMLParser
from typing import Iterable


def split_text(text: str, chunk_size: int = 700, overlap: int = 80) -> list[str]:
    """Split text into overlapping chunks while preserving readable boundaries."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap < 0:
        raise ValueError("overlap must be non-negative")
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")

    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(start + chunk_size, len(cleaned))
        chunk = cleaned[start:end]
        chunks.append(chunk)
        if end == len(cleaned):
            break
        start = max(start + chunk_size - overlap, end - overlap)
    return chunks


class _VisibleTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr"}:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr"}:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data)

    def text(self) -> str:
        return " ".join("".join(self.parts).split())


def _html_to_text(content: str) -> str:
    parser = _VisibleTextParser()
    parser.feed(content)
    parser.close()
    return parser.text()


def extract_epub_sections(path: str) -> list[dict[str, str]]:
    """Extract EPUB document sections with their visible title and text."""
    try:
        import ebooklib
        from ebooklib import epub
    except ModuleNotFoundError as exc:
        raise RuntimeError("Install pergamos[rag] to enable EPUB extraction") from exc

    book = epub.read_epub(path)
    sections: list[dict[str, str]] = []
    for item in book.get_items():
        if item.get_type() not in {ebooklib.ITEM_DOCUMENT}:
            continue
        if item.get_name().lower().endswith(("nav.xhtml", "nav.html", "toc.xhtml", "toc.html")):
            continue
        content = item.get_content()
        if not content:
            continue
        try:
            text = content.decode("utf-8", errors="ignore")
        except Exception:
            text = str(content)

        heading = ""
        heading_parser = _VisibleTextParser()
        import re
        heading_match = re.search(r"<h[1-6][^>]*>(.*?)</h[1-6]>", text, flags=re.IGNORECASE | re.DOTALL)
        if heading_match:
            heading_parser.feed(heading_match.group(1))
            heading = heading_parser.text()

        plain_text = _html_to_text(text)
        title = heading or str(getattr(item, "title", "") or getattr(item, "name", "") or "")
        if plain_text:
            sections.append({"title": title, "text": plain_text})
    return sections


def _iter_epub_texts(book) -> Iterable[str]:
    import ebooklib
    from ebooklib import epub

    for item in book.get_items():
        if item.get_type() == ebooklib.ITEM_DOCUMENT:
            content = item.get_content()
            if not content:
                continue
            try:
                text = content.decode("utf-8", errors="ignore")
            except Exception:
                text = str(content)
            plain_text = _html_to_text(text)
            if plain_text:
                yield plain_text


def extract_text_from_epub(path: str) -> str:
    """Extract readable text from an EPUB file."""
    try:
        from ebooklib import epub
    except ModuleNotFoundError as exc:  # pragma: no cover - exercised only when optional dep is missing
        raise RuntimeError("Install pergamos[rag] to enable EPUB extraction") from exc

    book = epub.read_epub(path)
    return "\n".join(_iter_epub_texts(book))


def extract_pdf_pages(path: str) -> list[dict[str, object]]:
    """Extract visible text and a 1-based page number for every PDF page."""
    try:
        from pypdf import PdfReader
    except ModuleNotFoundError as exc:
        raise RuntimeError("Install pergamos[rag] to enable PDF extraction") from exc

    reader = PdfReader(path)
    pages: list[dict[str, object]] = []
    for page_number, page in enumerate(reader.pages, start=1):
        page_text = " ".join((page.extract_text() or "").split())
        if page_text:
            pages.append({"page": page_number, "text": page_text})
    return pages


def extract_text_from_pdf(path: str) -> str:
    """Extract readable text from a PDF file."""
    try:
        from pypdf import PdfReader
    except ModuleNotFoundError as exc:  # pragma: no cover - exercised only when optional dep is missing
        raise RuntimeError("Install pergamos[rag] to enable PDF extraction") from exc

    reader = PdfReader(path)
    pages = []
    for page in reader.pages:
        page_text = page.extract_text() or ""
        if page_text:
            pages.append(page_text)
    return "\n\n".join(pages)
