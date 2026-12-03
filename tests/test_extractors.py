from pathlib import Path

from ebooklib import epub

from pergamos.rag.benchmark import compare_strategies
from pergamos.rag.evaluation import validate_metrics
from pergamos.rag.extractors import extract_epub_sections, extract_pdf_pages, extract_text_from_epub, extract_text_from_pdf, split_text
from pergamos.rag.indexer import BookRAGIndex


class _Vectors(list):
    def tolist(self):
        return list(self)


class _Embedder:
    def encode(self, documents):
        return _Vectors([[float(index)] for index, _ in enumerate(documents)])


class _Collection:
    def __init__(self):
        self.records = {}

    def get(self, where):
        return {"ids": [chunk_id for chunk_id in self.records if self.records[chunk_id]["metadata"]["book_id"] == str(where["book_id"])]}

    def upsert(self, ids, documents, embeddings, metadatas):
        for chunk_id, document, embedding, metadata in zip(ids, documents, embeddings, metadatas):
            self.records[chunk_id] = {"document": document, "embedding": embedding, "metadata": metadata}

    def delete(self, ids):
        for chunk_id in ids:
            self.records.pop(chunk_id, None)


def make_minimal_pdf(path: Path) -> None:
    stream = b"BT /F1 12 Tf 72 720 Td (Consensus across distributed nodes.) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode())
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")

    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode()
    )
    path.write_bytes(pdf)


def test_extract_real_epub(tmp_path):
    book = epub.EpubBook()
    book.set_identifier("test-epub")
    book.set_title("Consensus")
    book.set_language("en")
    chapter = epub.EpubHtml(title="Agreement", file_name="agreement.xhtml", lang="en")
    chapter.content = "<html><body><h1>Agreement</h1><p>Consensus across distributed nodes.</p></body></html>"
    book.add_item(chapter)
    book.toc = (epub.Link("agreement.xhtml", "Agreement", "agreement"),)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav", chapter]

    path = tmp_path / "consensus.epub"
    epub.write_epub(str(path), book)

    text = extract_text_from_epub(str(path))

    assert "Agreement" in text
    assert "Consensus across distributed nodes." in text
    assert "<h1>" not in text

    sections = extract_epub_sections(str(path))
    assert sections
    assert sections[0]["title"] == "Agreement"
    assert "Consensus across distributed nodes." in sections[0]["text"]


def test_extract_real_pdf(tmp_path):
    path = tmp_path / "consensus.pdf"
    make_minimal_pdf(path)

    text = extract_text_from_pdf(str(path))

    assert "Consensus across distributed nodes." in text
    assert extract_pdf_pages(str(path)) == [{"page": 1, "text": "Consensus across distributed nodes."}]


def test_index_real_epub_end_to_end(tmp_path, monkeypatch):
    book = epub.EpubBook()
    book.set_identifier("index-test")
    book.set_title("Consensus")
    book.set_language("en")
    chapter = epub.EpubHtml(title="Agreement", file_name="agreement.xhtml", lang="en")
    chapter.content = "<html><body><h1>Agreement</h1><p>Consensus across distributed nodes enables fault tolerance.</p></body></html>"
    book.add_item(chapter)
    book.toc = (epub.Link("agreement.xhtml", "Agreement", "agreement"),)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav", chapter]

    source = tmp_path / "index-test.epub"
    epub.write_epub(str(source), book)

    index = BookRAGIndex()
    index.collection = _Collection()
    index._embedder = _Embedder()

    def copy_source(url, destination):
        destination.write_bytes(source.read_bytes())
        return destination

    monkeypatch.setattr(index, "download_book", copy_source)

    chunks = index.index_book("42", "Consensus", "https://example.test/consensus.epub", "epub")

    assert chunks
    assert any("Consensus across distributed nodes" in record["document"] for record in index.collection.records.values())
    assert all(record["metadata"]["source_fingerprint"] for record in index.collection.records.values())
    assert all(record["metadata"]["section"] == "Agreement" for record in index.collection.records.values())


def test_index_real_pdf_page_metadata(tmp_path, monkeypatch):
    path = tmp_path / "consensus.pdf"
    make_minimal_pdf(path)

    index = BookRAGIndex()
    index.collection = _Collection()
    index._embedder = _Embedder()

    def copy_source(url, destination):
        destination.write_bytes(path.read_bytes())
        return destination

    monkeypatch.setattr(index, "download_book", copy_source)

    chunks = index.index_book("77", "Consensus", "https://example.test/consensus.pdf", "pdf")

    assert chunks
    assert all(record["metadata"]["page_number"] == 1 for record in index.collection.records.values())


def test_real_epub_pdf_benchmark_thresholds(tmp_path, monkeypatch):
    epub_path = tmp_path / "consensus.epub"
    epub_book = epub.EpubBook()
    epub_book.set_identifier("epub-benchmark")
    epub_book.set_title("Consensus")
    epub_book.set_language("en")
    chapter = epub.EpubHtml(title="Agreement", file_name="agreement.xhtml", lang="en")
    chapter.content = "<html><body><h1>Agreement</h1><p>Consensus algorithms let distributed nodes agree on a shared value.</p></body></html>"
    epub_book.add_item(chapter)
    epub_book.toc = (epub.Link("agreement.xhtml", "Agreement", "agreement"),)
    epub_book.add_item(epub.EpubNcx())
    epub_book.add_item(epub.EpubNav())
    epub_book.spine = ["nav", chapter]
    epub.write_epub(str(epub_path), epub_book)

    pdf_path = tmp_path / "fault-tolerance.pdf"
    make_minimal_pdf(pdf_path)

    index = BookRAGIndex()
    index.collection = _Collection()
    index._embedder = _Embedder()

    def copy_source(url, destination):
        source = epub_path if str(destination).endswith(".epub") else pdf_path
        destination.write_bytes(source.read_bytes())
        return destination

    monkeypatch.setattr(index, "download_book", copy_source)

    epub_chunks = index.index_book("42", "Consensus", "https://example.test/consensus.epub", "epub")
    pdf_chunks = index.index_book("77", "Fault Tolerance", "https://example.test/fault-tolerance.pdf", "pdf")

    assert epub_chunks
    assert pdf_chunks

    corpus = [
        {"query": "shared value distributed consensus", "relevant_ids": ["42:0"]},
        {"query": "distributed nodes", "relevant_ids": ["77:0"]},
    ]

    def rank(query, k):
        query_terms = set(query.lower().split())
        ranked = []
        for chunk_id, record in index.collection.records.items():
            document = record["document"].lower()
            score = sum(term in document for term in query_terms)
            ranked.append((score, chunk_id))
        ranked.sort(key=lambda item: (-item[0], item[1]))
        return [chunk_id for _, chunk_id in ranked[:k]]

    result = compare_strategies(
        corpus,
        {"vector": rank, "metadata": rank, "hybrid": rank},
        k=2,
    )

    for metrics in result.values():
        validated = validate_metrics(metrics, minimum_recall=1.0, minimum_mrr=0.5)
        assert validated["passed"] is True


def test_split_text_preserves_overlap():
    chunks = split_text("abcdefghij", chunk_size=6, overlap=2)

    assert chunks == ["abcdef", "efghij"]
