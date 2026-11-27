"""Offline ingestion of the project's downloaded-reference manifest."""
import hashlib
import json
from pathlib import Path

from ai_drought_agent.app.config.embedding_factory import EmbeddingClient
from ai_drought_agent.app.database.repositories.document_repository import DocumentRepository


def corpus_file(root: Path, relative: str) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("Document path must name a file inside the corpus")
    if path.stat().st_size > 80 * 1024 * 1024:
        raise ValueError("Document exceeds the 80 MiB intake limit")
    return path


def extract_pages(path: Path) -> tuple[list[tuple[int, str]], list[str]]:
    if path.suffix.lower() == ".pdf":
        from langchain_community.document_loaders import PyPDFLoader

        # PyPDFLoader emits one LangChain Document per page, with zero-based page metadata.
        from pypdf.errors import LimitReachedError

        warnings = []
        try:
            documents = PyPDFLoader(
                str(path), mode="page", extraction_mode="layout",
                extraction_kwargs={"layout_mode_strip_rotated": False},
            ).load()
        except LimitReachedError:
            from langchain_community.document_loaders import PyMuPDFLoader

            documents = PyMuPDFLoader(str(path)).load()
            warnings.append("Used LangChain PyMuPDFLoader fallback after pypdf content-stream limit.")
        pages = []
        for document in documents:
            number = document.metadata["page"] + 1
            if number > 1000:
                raise ValueError("PDF exceeds 1000-page intake limit")
            text = document.page_content.strip()
            if "\x00" in text:
                # PostgreSQL text cannot store NUL characters emitted by some PDFs.
                text = text.replace("\x00", " ")
                warnings.append(f"PDF page {number}: removed NUL extraction artifacts; inspect source text.")
            if len(text) < 40 or text.count("\ufffd") > len(text) * .05:
                warnings.append(f"PDF page {number}: sparse/garbled extraction; inspect for blank page or OCR.")
                continue
            pages.append((number, text))
        return pages, warnings
    if path.suffix.lower() in {".html", ".htm"}:
        from langchain_community.document_loaders import BSHTMLLoader

        raw = path.read_text(encoding="utf-8", errors="replace")
        if any(marker in raw.lower() for marker in ("just a moment...", "access denied", "verify you are human")):
            raise ValueError("Web snapshot appears to be an access challenge")
        documents = BSHTMLLoader(
            str(path), open_encoding="utf-8", bs_kwargs={"features": "html.parser"},
            get_text_separator="\n",
        ).load()
        return [(1, documents[0].page_content)], ["HTML snapshot: page 1 means snapshot, not a PDF page."]
    raise ValueError("Only PDF and HTML files are supported")


def chunk_pages(pages, document_id, version):
    from langchain_core.documents import Document
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    splitter = RecursiveCharacterTextSplitter(chunk_size=2400, chunk_overlap=300, add_start_index=True)
    documents = [Document(page_content=text, metadata={"pdf_page": page}) for page, text in pages]
    chunks = []
    for document in splitter.split_documents(documents):
        number, start = document.metadata["pdf_page"], document.metadata["start_index"]
        body = document.page_content
        identity = f"{document_id}|{version}|{number}|{start}|{body}"
        chunks.append({"chunk_id": hashlib.sha256(identity.encode()).hexdigest(),
                       "pdf_page": number, "text": body})
    return chunks


class DocumentIngestionService:
    def __init__(self, root, repository=None, embeddings=None):
        self.root = Path(root).resolve()
        self.repository = repository
        self.embeddings = embeddings

    def ingest(self, manifest: Path, *, dry_run=False, include_web=False):
        records = json.loads(manifest.read_text(encoding="utf-8"))
        report = []
        seen = set()
        if not dry_run:
            self.repository = self.repository or DocumentRepository()
            self.embeddings = self.embeddings or EmbeddingClient()
        for record in records:
            item = {"reference": record.get("reference"), "status": "skipped"}
            try:
                document_id = f"ref-{int(record['reference']):02d}"
                if document_id in seen:
                    raise ValueError("Duplicate reference in manifest")
                seen.add(document_id)
                admitted = record.get("status") == "downloaded_pdf" or (
                    include_web and record.get("status") == "saved_webpage")
                if not admitted:
                    item["reason"] = "Not an admitted complete PDF (or explicitly included web snapshot)"
                    report.append(item)
                    continue
                path = corpus_file(self.root, record["file"])
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                if record.get("sha256") and record["sha256"] != digest:
                    raise ValueError("File checksum differs from manifest; review the changed source first")
                metadata = {
                    "document_id": document_id, "document_version": digest,
                    "title": record.get("verified_title") or record["title"],
                    "source_url": record.get("source_url") or record.get("download_url"), "doi": record.get("doi"),
                    "version_note": record.get("version_note", ""),
                    "source_type": record.get("type", "paper"), "relative_path": record["file"],
                    "retrieved_at_utc": record.get("retrieved_at_utc"),
                }
                if not metadata["source_url"]:
                    raise ValueError("Document requires a source URL or download URL for citations")
                if not dry_run and self.repository.has_version(document_id, digest, self.embeddings.index_version):
                    item["status"] = "unchanged"
                    report.append(item)
                    continue
                pages, warnings = extract_pages(path)
                chunks = chunk_pages(pages, document_id, digest)
                if not chunks or sum(len(c["text"]) for c in chunks) < 200:
                    raise ValueError("Insufficient extracted text; inspect source and OCR before ingestion")
                metadata["extraction_warnings"] = warnings
                item.update(chunks=len(chunks), warnings=warnings)
                if dry_run:
                    item["status"] = "ready"
                else:
                    vectors = []
                    for start in range(0, len(chunks), 32):
                        vectors.extend(self.embeddings.embed([
                            metadata["title"] + "\n" + c["text"] for c in chunks[start:start + 32]
                        ]))
                    self.repository.replace(metadata, chunks, vectors, self.embeddings.index_version)
                    item["status"] = "indexed"
            except Exception as exc:
                # Avoid leaking DB connection strings or provider response bodies into reports.
                item.update(status="failed", reason=str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
            report.append(item)
        return report
