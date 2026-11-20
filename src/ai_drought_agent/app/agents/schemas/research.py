from pydantic import BaseModel, Field
from ai_drought_agent.app.agents.schemas.retrieval import DocumentCitation, VerifiedDocumentCitation


class ResearchSource(BaseModel):
    title: str
    url: str
    finding: str


class ResearchAnswer(BaseModel):
    summary: str = Field(min_length=1)
    sources: list[ResearchSource]
    limitations: list[str]
    document_citations: list[DocumentCitation] = Field(default_factory=list)
    verified_document_citations: list[VerifiedDocumentCitation] = Field(default_factory=list)
