"""Contracts shared by ingestion, retrieval, MCP, and citation validation."""
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, model_validator


class DocumentQuery(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=6, ge=1, le=10)
    document_ids: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def nonempty_query(self):
        self.query = self.query.strip()
        if not self.query:
            raise ValueError("Query cannot be blank")
        return self


class DocumentPassage(BaseModel):
    chunk_id: str
    document_id: str
    document_version: str
    index_version: str
    title: str
    source_url: HttpUrl
    doi: str | None = None
    pdf_page: int = Field(ge=1)
    text: str
    version_note: str = ""
    score: float = 0


class RetrievalResult(BaseModel):
    status: Literal["ok", "no_evidence", "unavailable", "invalid_request"]
    mode: str = "hybrid_rrf"
    index_version: str = ""
    passages: list[DocumentPassage] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    truncated: bool = False


class DocumentCitation(BaseModel):
    """A claim tied to evidence actually returned during this invocation."""
    chunk_id: str
    finding: str = Field(min_length=1)
    quote: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def nonempty_evidence(self):
        self.finding, self.quote = self.finding.strip(), self.quote.strip()
        if not self.finding or not self.quote:
            raise ValueError("Finding and quote must contain text")
        return self


class VerifiedDocumentCitation(DocumentCitation):
    document_id: str
    document_version: str
    title: str
    source_url: HttpUrl
    pdf_page: int
    version_note: str = ""
