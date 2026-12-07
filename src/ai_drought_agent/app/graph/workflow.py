from langgraph.graph import END, START, StateGraph
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from ai_drought_agent.app.agents.routers.schemas import RouteDecision

from ai_drought_agent.app.graph.nodes import (
    analytic_node,
    answer_node,
    conversation_node,
    explore_node,
    route_node,
    research_node,
    validate_node,
    visualization_node,
)
from ai_drought_agent.app.graph.state import AppState


def choose_route(state):
    route = state["route"].route
    return route if route in {"explore", "analytic", "research", "visualize"} else "conversation"

builder = StateGraph(AppState)
builder.add_node("router", route_node)
builder.add_node("explore", explore_node)
builder.add_node("analytic", analytic_node)
builder.add_node("research", research_node)
builder.add_node("visualize", visualization_node)
builder.add_node("validate", validate_node)
builder.add_node("answer", answer_node)
builder.add_node("conversation", conversation_node)

builder.add_edge(START, "router")
builder.add_conditional_edges("router", choose_route, {
    "explore": "explore", "analytic": "analytic", "research": "research",
    "visualize": "visualize", "conversation": "conversation"
})
builder.add_edge("explore", END)
builder.add_edge("analytic", "validate")
builder.add_edge("research", "answer")
builder.add_edge("visualize", "validate")
builder.add_edge("validate", "answer")
builder.add_edge("answer", END)
builder.add_edge("conversation", END)

checkpointer = MemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=[
    (RouteDecision.__module__, RouteDecision.__name__),
]))
graph = builder.compile(checkpointer=checkpointer)
