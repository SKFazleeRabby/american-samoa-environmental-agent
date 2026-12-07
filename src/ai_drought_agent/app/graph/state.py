from typing import NotRequired
from langgraph.graph import MessagesState
from ai_drought_agent.app.agents.routers.schemas import RouteDecision


class AppState(MessagesState):
    route : NotRequired[RouteDecision]
    analysis_answer: NotRequired[dict | None]
    visualization_answer: NotRequired[dict | None]
    chat_answer: NotRequired[dict | None]
    research_answer: NotRequired[dict | None]
    observation_selection: NotRequired[dict | None]
    observation_result: NotRequired[dict | None]
    availability_result: NotRequired[dict | None]

