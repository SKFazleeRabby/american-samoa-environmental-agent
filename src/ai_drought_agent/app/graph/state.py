from typing import NotRequired
from langgraph.graph import MessagesState
from ai_drought_agent.app.agents.routers.schemas import RouteDecision


class AppState(MessagesState):
    route : NotRequired[RouteDecision]

