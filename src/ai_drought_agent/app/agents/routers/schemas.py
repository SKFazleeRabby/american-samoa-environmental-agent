from typing import Literal
from pydantic import BaseModel


class RouteDecision(BaseModel):
    route: Literal["explore", "analytic", "research", "visualize", "dashboard", "conversation"]
    intent: Literal ["EXPLORE", "ANALYTICAL", "KNOWLEDGE", "HYBRID", "VISUALIZATION", "CONVERSATIONAL"]
    decision_question: bool = False
    data_required: bool = False
    rag_required: bool = False
    web_required: bool = False
    methodology_required: bool = False
    drought_required: bool = False
    historical_comparison_required: bool = False
    explore_operation: Literal['observations', 'catalog', 'availability'] | None = None
    visualization_required: bool = False
    effort: Literal["low", "medium", "high"] = "low"
    rationale: str

