from langgraph.graph import END, START, StateGraph
from langgraph.checkpoint.memory import MemorySaver

from ai_drought_agent.app.graph.nodes import conversation_node, explore_node, route_node
from ai_drought_agent.app.graph.state import AppState


def choose_route(state):
    return "explore" if state["route"].route == "explore" else "conversation"

builder = StateGraph(AppState)
builder.add_node("router", route_node)
builder.add_node("explore", explore_node)
builder.add_node("conversation", conversation_node)

builder.add_edge(START, "router")
builder.add_conditional_edges("router", choose_route, {
    "explore": "explore", "conversation": "conversation"
})
builder.add_edge("explore", END)
builder.add_edge("conversation", END)

checkpointer = MemorySaver()
graph = builder.compile(checkpointer=checkpointer)
