"""Frontend chat requests and final agent answers."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from ai_drought_agent.app.agents.schemas.answer import ChatAnswer


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    conversation_id: UUID | None = None


class ChatResponse(BaseModel):
    conversation_id: UUID
    answer: ChatAnswer
    route: Literal['explore', 'analytic', 'research', 'visualize', 'dashboard', 'conversation'] | None = None
