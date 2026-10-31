from ai_drought_agent.app.agents.explore_agent import ExploreAgent
from ai_drought_agent.app.agents.routers.router_agent import RouterAgent
from ai_drought_agent.app.config.model_factory import ModelFactory


def route_node(state):
    router = RouterAgent()
    decision = router.route(state["messages"][-1].content)
    return {"route": decision}

def conversation_node(state):
    conversational_model = ModelFactory.get("low")
    response = conversational_model.invoke(state["messages"])
    return {"messages": [response]}

def explore_node(state):
    explore_agent = ExploreAgent()
    result = explore_agent.invoke(state["messages"])
    return {"messages": [result["messages"][-1]]}