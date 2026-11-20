"""Bounded hybrid retrieval with page provenance and deterministic citation checks."""
import re

from ai_drought_agent.app.agents.schemas.retrieval import (
    DocumentCitation, DocumentPassage, DocumentQuery, RetrievalResult, VerifiedDocumentCitation,
)
from ai_drought_agent.app.config.embedding_factory import EmbeddingClient
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.database.repositories.document_repository import DocumentRepository


def passage(row, score=0):
    metadata = row["metadata"]
    return DocumentPassage(
        **{key: row[key] for key in ("chunk_id", "document_id", "document_version", "index_version", "pdf_page", "text")},
        title=metadata["title"], source_url=metadata["source_url"], doi=metadata.get("doi"),
        version_note=metadata.get("version_note", "") + (
            " HTML snapshot; page number denotes snapshot." if metadata.get("source_type") == "web" else ""
        ), score=score,
    )


class RetrievalService:
    def __init__(self, repository=None, embeddings=None):
        self.repository = repository or DocumentRepository()
        self.embeddings = embeddings or EmbeddingClient()

    def search(self, query: DocumentQuery) -> RetrievalResult:
        vector = self.embeddings.embed([query.query])[0]
        candidates = self.repository.candidates(
            query.query, vector, self.embeddings.index_version, query.document_ids,
        )
        selected = []
        used_pages = set()
        per_document = {}
        budget = max(100, min(settings.rag_context_max_chars, 40000))
        truncated = False
        warnings = []
        for row, score in candidates:
            key = (row["document_id"], row["pdf_page"])
            if key in used_pages:
                continue
            if not query.document_ids and per_document.get(key[0], 0) >= 3:
                continue
            hit = passage(row, score)
            if len(hit.text) > budget:
                truncated = True
                continue
            selected.append(hit)
            budget -= len(hit.text)
            used_pages.add(key)
            per_document[key[0]] = per_document.get(key[0], 0) + 1
            if row["metadata"].get("extraction_warnings"):
                warnings.append(f"{key[0]} has extraction warnings; consult its metadata.")
            if len(selected) >= query.top_k:
                break
        if selected:
            warnings.append("Retrieval rank is not confidence. Verify that passages support each claim.")
        return RetrievalResult(
            status="ok" if selected else "no_evidence", passages=selected,
            index_version=self.embeddings.index_version, truncated=truncated,
            warnings=list(dict.fromkeys(warnings)),
        )

    def get_passage(self, chunk_id: str):
        if not re.fullmatch(r"[0-9a-f]{64}", chunk_id):
            return RetrievalResult(status="invalid_request", warnings=["Invalid chunk ID"])
        row = self.repository.passage(chunk_id, self.embeddings.index_version)
        if row is None:
            return RetrievalResult(status="no_evidence")
        hit = passage(row)
        if len(hit.text) > min(settings.rag_context_max_chars, 40000):
            return RetrievalResult(status="unavailable", warnings=["Passage exceeds configured context budget"])
        return RetrievalResult(status="ok", passages=[hit], index_version=self.embeddings.index_version)


class EvidenceLedger:
    """Invocation-scoped evidence, never model-generated titles/pages/URLs."""
    def __init__(self):
        self.passages = {}

    def record(self, result: RetrievalResult):
        self.passages.update({p.chunk_id: p for p in result.passages})

    def verify(self, citations: list[DocumentCitation]):
        verified, issues = [], []
        for citation in citations:
            hit = self.passages.get(citation.chunk_id)
            normalize = lambda text: " ".join(text.split())
            if hit is None or normalize(citation.quote) not in normalize(hit.text):
                issues.append("A document citation was rejected because its ID or quote was not retrieved.")
                continue
            verified.append(VerifiedDocumentCitation(
                **citation.model_dump(), document_id=hit.document_id,
                document_version=hit.document_version, title=hit.title, source_url=hit.source_url,
                pdf_page=hit.pdf_page, version_note=hit.version_note,
            ))
        return verified, list(dict.fromkeys(issues))
