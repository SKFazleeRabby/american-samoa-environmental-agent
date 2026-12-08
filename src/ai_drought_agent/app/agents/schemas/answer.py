from typing import Literal
from pydantic import BaseModel, Field, HttpUrl, JsonValue

from ai_drought_agent.app.agents.schemas.visualization import PlotlyVisualization


class ChatEvidence(BaseModel):
    id: str
    kind: Literal['data', 'document', 'web']
    title: str
    verification: Literal['tool_result', 'retrieved', 'citation_verified']
    cited: bool = False
    selection: dict[str, JsonValue] = Field(default_factory=dict)
    preview: JsonValue = None
    truncated: bool = False
    url: HttpUrl | None = None
    pdf_page: int | None = Field(default=None, ge=1)
    quote: str = ''
    finding: str = ''
    version_note: str = ''


class ChatAnswer(BaseModel):
    content: str
    visualizations: list[PlotlyVisualization] = Field(default_factory=list)
    evidence: list[ChatEvidence] = Field(default_factory=list, exclude_if=lambda value: not value)
